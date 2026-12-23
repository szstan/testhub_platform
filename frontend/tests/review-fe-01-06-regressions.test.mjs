import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { nextTick } from 'vue'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const icons = Object.fromEntries(['Search', 'DataAnalysis', 'Collection', 'Document', 'CircleCheck', 'Warning', 'Download', 'Plus', 'Check', 'MagicStick', 'Upload', 'Edit', 'Delete'].map(name => [name, {}]))
const appHelpers = {
  getExecutionStatusType: value => value,
  getExecutionStatusText: value => value,
  getDisplayStatus: () => ({ type: 'info', text: 'status' }),
  formatDateTime: value => value,
}
const responseRows = (id, count = 1) => ({ data: { results: [{ id }], count } })

async function appReport(t, api = {}) {
  const h = await loadSfcSetup('src/views/app-automation/reports/ReportList.vue', {
    '@element-plus/icons-vue': icons,
    '@/api/app-automation.js': {
      getAppProjects: async () => ({ data: { count: 0, results: [] } }),
      getExecutionList: async () => responseRows(0, 0),
      getExecutionDetail: async () => ({ data: {} }),
      deleteExecution: async () => ({}),
      getTestSuiteList: async () => responseRows(0, 0),
      getTestSuiteExecutions: async () => ({ data: { data: [] } }),
      ...api,
    },
    '@/utils/app-automation-helpers.js': appHelpers,
    '@/utils/app-automation-report.mjs': { openAppExecutionReport: async () => ({ opened: true }) },
  })
  t.after(h.dispose)
  return h
}

for (const spec of [
  { label: 'suite', api: 'getTestSuiteList', load: 'loadSuiteReports', data: 'suiteReports', paging: 'suitePagination', filter: 'suiteProjectFilter', error: 'suiteLoadError' },
  { label: 'case', api: 'getExecutionList', load: 'loadCaseReports', data: 'caseReports', paging: 'casePagination', filter: 'caseProjectFilter', error: 'caseLoadError' },
]) {
  test(`APP ${spec.label} report requests fence stale success and failure and recover from a current error`, async t => {
    const staleSuccess = deferred()
    const staleFailure = deferred()
    let failCurrent = true
    const api = {
      [spec.api]: params => {
        if (params.project === 1) return staleSuccess.promise
        if (params.project === 3) return staleFailure.promise
        if (params.project === 4 && failCurrent) throw new Error('current query failed')
        return Promise.resolve(responseRows(params.project, params.project * 10))
      },
    }
    const h = await appReport(t, api)
    const state = h.state

    state[spec.filter].value = 1
    const oldSuccess = state[spec.load]()
    state[spec.filter].value = 2
    await state[spec.load]()
    staleSuccess.resolve(responseRows(1, 45))
    await oldSuccess
    assert.deepEqual([state[spec.data].value[0].id, state[spec.paging].total], [2, 20])

    state[spec.filter].value = 3
    const oldFailure = state[spec.load]()
    state[spec.filter].value = 2
    await state[spec.load]()
    staleFailure.reject(new Error('stale query failed'))
    await oldFailure
    assert.deepEqual([state[spec.data].value[0].id, state[spec.error].value, state[`${spec.label}Loading`].value], [2, false, false])

    state[spec.filter].value = 4
    await state[spec.load]()
    assert.deepEqual([plain(state[spec.data].value), state[spec.paging].total, state[spec.error].value], [[], 0, true])
    failCurrent = false
    await state[spec.load]()
    assert.deepEqual([state[spec.data].value[0].id, state[spec.paging].total, state[spec.error].value], [4, 40, false])
  })

  test(`APP ${spec.label} pagination preserves its total until a normal page request settles`, async t => {
    const pageTwo = deferred()
    const calls = []
    const h = await appReport(t, {
      [spec.api]: params => {
        calls.push({ ...params })
        return params.page === 2 ? pageTwo.promise : Promise.resolve(responseRows(1, 35))
      },
    })
    const state = h.state
    await state[spec.load]()
    state[spec.paging].current = 2
    const pending = state[spec.load]()
    assert.deepEqual([state[spec.paging].current, state[spec.paging].total, calls.length], [2, 35, 2])
    pageTwo.resolve(responseRows(21, 35))
    await pending
    assert.deepEqual([state[spec.paging].current, state[spec.paging].total, state[spec.data].value[0].id], [2, 35, 21])
  })

  test(`APP ${spec.label} filter and reset searches start from page one`, async t => {
    const calls = []
    const h = await appReport(t, {
      [spec.api]: async params => { calls.push({ ...params }); return responseRows(1, 1) },
    })
    const state = h.state
    state[spec.paging].current = 3
    state[spec.filter].value = 11
    await state[`search${spec.label === 'suite' ? 'Suite' : 'Case'}Reports`]()
    assert.deepEqual([calls.at(-1).project, calls.at(-1).page], [11, 1])

    state[spec.paging].current = 5
    state[spec.filter].value = 12
    if (spec.label === 'suite') {
      state.suiteSearch.value = 'kept until reset'
      state.suiteStatusFilter.value = 'failed'
    } else {
      state.caseSearch.value = 'kept until reset'
      state.caseStatusFilter.value = 'failed'
    }
    await state[`reset${spec.label === 'suite' ? 'Suite' : 'Case'}Filters`]()
    assert.deepEqual([calls.at(-1).page, calls.at(-1).project, calls.at(-1).search], [1, undefined, undefined])
  })
}

test('APP report template and error messages resolve in both shipped dictionaries', async () => {
  const source = await readFile(new URL('../src/views/app-automation/reports/ReportList.vue', import.meta.url), 'utf8')
  const keys = new Set([...source.matchAll(/\bt\('appAutomation\.([\w.]+)'/g)].map(match => match[1]))
  assert.ok(keys.has('report.messages.retryLoad') && keys.has('report.messages.loadProjectsFailed'))
  for (const lang of ['zh-cn', 'en']) {
    const file = new URL(`../src/locales/lang/${lang}/app-automation.js`, import.meta.url)
    const { default: dictionary } = await import(`data:text/javascript,${encodeURIComponent(await readFile(file, 'utf8'))}`)
    for (const key of keys) {
      const text = key.split('.').reduce((node, segment) => node?.[segment], dictionary)
      assert.ok(typeof text === 'string' && text.trim(), `${lang}: ${key}`)
    }
  }
})

test('APP project chooser follows every project page and a failed page can be retried', async t => {
  const projects = Array.from({ length: 101 }, (_, index) => ({ id: index + 1, name: `Project ${index + 1}` }))
  const calls = []
  let failSecondPage = false
  const h = await appReport(t, {
    getAppProjects: async params => {
      calls.push({ ...params })
      if (failSecondPage && params.page === 2) throw new Error('second page unavailable')
      const size = params.page_size
      const start = (params.page - 1) * size
      const results = projects.slice(start, start + size)
      return { data: { count: projects.length, results, next: start + size < projects.length ? '?page=2' : null } }
    },
  })

  await h.state.loadProjects()
  assert.deepEqual([h.state.projectList.value.length, h.state.projectList.value.at(-1).id], [101, 101])
  assert.deepEqual(calls.map(call => call.page), [1, 2])

  failSecondPage = true
  await h.state.loadProjects()
  assert.deepEqual([h.state.projectList.value.length, h.state.projectLoadError.value], [0, true])
  failSecondPage = false
  await h.state.loadProjects()
  assert.deepEqual([h.state.projectList.value.length, h.state.projectList.value.at(-1).id, h.state.projectLoadError.value], [101, 101, false])

  const source = await readFile(new URL('../src/views/app-automation/reports/ReportList.vue', import.meta.url), 'utf8')
  assert.match(source, /v-if="projectLoadError"[\s\S]*?@click="loadProjects"/)
  assert.match(source, /v-if="suiteLoadError"[\s\S]*?@click="loadSuiteReports"/)
  assert.match(source, /v-if="caseLoadError"[\s\S]*?@click="loadCaseReports"/)
})

test('APP suite execution history clears on switch, ignores stale completion, and retries the selected suite', async t => {
  const suiteA = deferred()
  let suiteBReads = 0
  const h = await appReport(t, {
    getTestSuiteExecutions: id => {
      if (id === 1) return suiteA.promise
      if (++suiteBReads === 1) throw new Error('suite B history unavailable')
      return Promise.resolve({ data: { data: [{ id: 202 }] } })
    },
  })
  const suiteARequest = h.state.viewSuiteExecutions({ id: 1, name: 'Suite A' })
  await h.state.viewSuiteExecutions({ id: 2, name: 'Suite B' })
  assert.deepEqual([h.state.suiteExecRecords.value.length, h.state.suiteExecError.value, h.state.selectedSuite.value.id], [0, true, 2])
  suiteA.resolve({ data: { data: [{ id: 101 }] } })
  await suiteARequest
  assert.deepEqual([h.state.suiteExecRecords.value.length, h.state.suiteExecError.value], [0, true])
  await h.state.retrySuiteExecutions()
  assert.deepEqual([h.state.suiteExecRecords.value[0].id, h.state.suiteExecError.value, h.state.suiteExecLoading.value], [202, false, false])

  const source = await readFile(new URL('../src/views/app-automation/reports/ReportList.vue', import.meta.url), 'utf8')
  assert.match(source, /v-if="suiteExecError"[\s\S]*?@click="retrySuiteExecutions"/)
})

const reportPaths = [
  '/reports/reports/dashboard/',
  '/reports/reports/status_distribution/',
  '/reports/reports/execution_trend/',
  '/reports/reports/defect_distribution/',
  '/reports/reports/failed_cases_top/',
  '/reports/reports/ai_efficiency/',
  '/reports/reports/team_workload/',
]
const responseForReport = (path, project) => {
  if (path.endsWith('/dashboard/')) return { data: { project, total_cases: project * 10 } }
  if (path.endsWith('/status_distribution/')) return { data: { passed: project * 10, failed: 1 } }
  if (path.endsWith('/execution_trend/')) return { data: [{ date: `project-${project}`, count: project }] }
  if (path.endsWith('/defect_distribution/')) return { data: [{ name: `project-${project}`, value: project }] }
  if (path.endsWith('/failed_cases_top/')) return { data: [{ id: project, project }] }
  if (path.endsWith('/ai_efficiency/')) return { data: { project, ai_vs_manual: { ai: project, manual: 2 } } }
  if (path.endsWith('/team_workload/')) return { data: [{ username: `project-${project}`, execution_count: project, defect_count: 1 }] }
  throw new Error(`Unexpected report endpoint: ${path}`)
}

async function aiReport(t, get) {
  const charts = {}
  const h = await loadSfcSetup('src/views/reports/AiTestReport.vue', {
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/api/reports': { exportTestReport: async () => ({ data: new Blob(['report']) }) },
    '@/utils/api': { default: { get } },
    'echarts/core': { use() {}, init: element => {
      const chart = { options: [], clears: 0, resize() {}, dispose() {}, setOption(option) { this.options.push(option) }, clear() { this.clears += 1 } }
      charts[element.chart] = chart
      return chart
    } },
    'echarts/charts': { BarChart: {}, LineChart: {}, PieChart: {} },
    'echarts/components': { GridComponent: {}, LegendComponent: {}, TooltipComponent: {} },
    'echarts/renderers': { CanvasRenderer: {} },
  }, { window: { addEventListener() {}, removeEventListener() {} }, console: { error() {} } })
  t.after(h.dispose)
  for (const name of ['status', 'trend', 'defect', 'aiEfficiency', 'workload']) h.state[`${name}ChartRef`].value = { chart: name }
  h.state.initCharts()
  return { ...h, charts }
}

test('AI report keeps dashboard and every chart on one filter snapshot after old success and failure', async t => {
  const oldDashboard = deferred()
  const oldFailedCases = deferred()
  const calls = []
  const h = await aiReport(t, (path, { params }) => {
    calls.push({ path, ...params })
    if (params.project === 1 && path.endsWith('/dashboard/')) return oldDashboard.promise
    if (params.project === 1 && path.endsWith('/failed_cases_top/')) return oldFailedCases.promise
    return Promise.resolve(responseForReport(path, params.project))
  })

  h.state.filters.project = 1
  h.state.filters.days = 30
  const oldRequest = h.state.handleFilterChange()
  h.state.filters.project = 2
  h.state.filters.days = 14
  const chartClearsBefore = Object.fromEntries(Object.entries(h.charts).map(([name, chart]) => [name, chart.clears]))
  const currentRequest = h.state.handleFilterChange()
  assert.ok(Object.entries(h.charts).every(([name, chart]) => chart.clears === chartClearsBefore[name] + 1))
  await currentRequest
  assert.deepEqual([h.state.dashboardData.value.project, h.state.failedCasesTop.value[0].project, h.state.aiData.value.project], [2, 2, 2])
  assert.equal(h.charts.status.options.at(-1).series[0].data[0].value, 20)
  assert.equal(h.charts.trend.options.at(-1).xAxis.data[0], 'project-2')
  assert.equal(h.charts.defect.options.at(-1).series[0].data[0].name, 'project-2')
  assert.deepEqual(calls.filter(call => call.project === 1).map(({ days }) => days), Array(7).fill(30))
  assert.deepEqual(calls.filter(call => call.project === 2).map(({ days }) => days), Array(7).fill(14))

  oldDashboard.resolve({ data: { project: 1, total_cases: 999 } })
  oldFailedCases.reject(new Error('late project A failure'))
  await oldRequest
  assert.deepEqual([h.state.dashboardData.value.project, h.state.failedCasesTop.value[0].project, h.state.aiData.value.project], [2, 2, 2])
  assert.equal(h.charts.status.options.at(-1).series[0].data[0].value, 20)
})

test('AI report clears each current failed resource and a later current load restores the full snapshot', async t => {
  let failingPath = ''
  const h = await aiReport(t, (path, { params }) => {
    if (path === failingPath) throw new Error(`failed ${path}`)
    return Promise.resolve(responseForReport(path, params.project))
  })

  h.state.filters.project = 6
  await h.state.handleFilterChange()
  for (const [index, path] of reportPaths.entries()) {
    failingPath = path
    h.state.filters.days = index + 8
    const beforeClears = Object.fromEntries(Object.entries(h.charts).map(([name, chart]) => [name, chart.clears]))
    await h.state.handleFilterChange()

    if (path.endsWith('/dashboard/')) assert.deepEqual(plain(h.state.dashboardData.value), {})
    if (path.endsWith('/failed_cases_top/')) assert.deepEqual(plain(h.state.failedCasesTop.value), [])
    if (path.endsWith('/ai_efficiency/')) assert.deepEqual(plain(h.state.aiData.value), {})
    const chartForPath = {
      '/reports/reports/status_distribution/': 'status',
      '/reports/reports/execution_trend/': 'trend',
      '/reports/reports/defect_distribution/': 'defect',
      '/reports/reports/ai_efficiency/': 'aiEfficiency',
      '/reports/reports/team_workload/': 'workload',
    }[path]
    if (chartForPath) assert.equal(h.charts[chartForPath].clears, beforeClears[chartForPath] + 2)
  }

  failingPath = ''
  h.state.filters.days = 22
  await h.state.handleFilterChange()
  assert.deepEqual([h.state.dashboardData.value.project, h.state.failedCasesTop.value[0].project, h.state.aiData.value.project], [6, 6, 6])
  assert.equal(h.charts.status.options.at(-1).series[0].data[0].value, 60)
})

test('Judge KB resets each filtered page and reports filtered result totals', async t => {
  const api = { exportKB: async () => ({}), parseKBText: async () => ({}), importKB: async () => ({}) }
  for (const resource of ['KB', 'KBCompany', 'KBPeriod', 'KBMetric', 'KBValue']) {
    api[`get${resource}List`] = async () => ({ data: [] })
    for (const action of ['create', 'update', 'delete']) api[`${action}${resource}`] = async () => ({ data: {} })
  }
  const h = await loadSfcSetup('src/views/llm-judge/KnowledgeBase.vue', {
    '@element-plus/icons-vue': icons,
    '@/api/llm-judge': api,
  })
  t.after(h.dispose)
  const state = h.state
  state.companies.value = Array.from({ length: 16 }, (_, index) => ({ id: index + 1, name: index === 0 ? 'match' : 'other', aliases: [] }))
  state.periods.value = Array.from({ length: 16 }, (_, index) => ({ id: index + 1, name: index === 0 ? 'match' : 'other', aliases: [] }))
  state.metrics.value = Array.from({ length: 16 }, (_, index) => ({ id: index + 1, name: index === 0 ? 'match' : 'other', aliases: [] }))
  state.values.value = Array.from({ length: 16 }, (_, index) => ({ id: index + 1, company: index === 0 ? 1 : 2, period: 3, metric: 4 }))

  for (const [page, filter, filtered, paged] of [
    ['pCompany', 'kwCompany', 'filteredCompanies', 'pagedCompanies'],
    ['pPeriod', 'kwPeriod', 'filteredPeriods', 'pagedPeriods'],
    ['pMetric', 'kwMetric', 'filteredMetrics', 'pagedMetrics'],
  ]) {
    state[page].value = 2
    state[filter].value = 'match'
    await nextTick()
    assert.deepEqual([state[page].value, state[filtered].value.length, state[paged].value.length], [1, 1, 1])
  }

  state.pValue.value = 2
  state.fCompany.value = 1
  await nextTick()
  assert.deepEqual([state.pValue.value, state.filteredValues.value.length, state.pagedValues.value.length], [1, 1, 1])

  const source = await readFile(new URL('../src/views/llm-judge/KnowledgeBase.vue', import.meta.url), 'utf8')
  for (const name of ['Companies', 'Periods', 'Metrics', 'Values']) assert.match(source, new RegExp(`:total="filtered${name}\\.length"`))
})
