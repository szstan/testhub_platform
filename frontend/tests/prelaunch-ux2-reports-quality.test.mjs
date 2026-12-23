import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const icons = Object.fromEntries(['Collection', 'Document', 'CircleCheck', 'Warning', 'Download', 'Refresh'].map(name => [name, {}]))
const charts = {
  'echarts/core': { use() {}, init: () => ({ setOption() {}, resize() {}, dispose() {} }) },
  'echarts/charts': { BarChart: {}, LineChart: {}, PieChart: {} },
  'echarts/components': { GridComponent: {}, LegendComponent: {}, TooltipComponent: {} },
  'echarts/renderers': { CanvasRenderer: {} }
}
const browser = { addEventListener() {}, removeEventListener() {} }

test('manual report selects projects beyond page one and sends the selected period to its summary', async t => {
  const calls = []
  const projects = Array.from({ length: 25 }, (_, index) => ({ id: index + 1, name: `Report project ${index + 1}` }))
  const h = await loadSfcSetup('src/views/reports/AiTestReport.vue', {
    ...charts, '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/utils/api': { default: { get: async (path, options) => {
      calls.push([path, plain(options || {})])
      if (path === '/projects/all/') return { data: projects }
      if (path === '/projects/') return { data: { results: projects.slice(0, 20), count: 25, next: '?page=2' } }
      return { data: {} }
    } } },
    '@/api/reports': { exportTestReport: async () => ({ data: new Blob() }) }
  }, { window: browser })
  t.after(h.dispose)
  await h.state.fetchProjects()
  assert.equal(h.state.projects.value.length, 25)
  h.state.filters.project = 25
  h.state.filters.days = 30
  await h.state.fetchDashboardData()
  assert.deepEqual(calls.at(-1), ['/reports/reports/dashboard/', { params: { project: 25, days: 30 } }])
})

test('quality dashboard uses total filtered counts beyond 200 with matching source filters', async t => {
  const calls = []
  const h = await loadSfcSetup('src/views/quality-intelligence/QualityDashboard.vue', {
    ...charts, '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/api/quality-intelligence': {
      getQualitySummary: async () => ({ data: { run_count: 1 } }),
      getQualityTrend: async () => ({ data: { points: [] } }),
      getQualityProfiles: async params => { calls.push(['profiles', plain(params)]); return { data: { count: 201, results: Array.from({ length: Math.min(params.page_size, 201) }, (_, id) => ({ id, reliability_status: 'FLAKY' })) } } },
      getQualityQuarantines: async params => { calls.push(['quarantines', plain(params)]); return { data: { count: 201, results: Array.from({ length: Math.min(params.page_size, 201) }, (_, id) => ({ id, status: 'ACTIVE' })) } } }
    }
  }, { window: browser })
  t.after(h.dispose)
  h.state.filters.value.source_type = 'API'
  await h.state.loadDashboard()
  assert.equal(h.state.flakyProfiles.value, 201)
  assert.equal(h.state.activeQuarantines.value, 201)
  assert.equal(calls.find(row => row[0] === 'profiles')[1].reliability_status, 'FLAKY')
  assert.equal(calls.find(row => row[0] === 'quarantines')[1].source_type, 'API')
})

test('cluster handoff loads readable names and submits chosen scoped owner and existing defect', async t => {
  const row = { id: 3, source_type: 'EXECUTION', project_type: 'PROJECT', project_id: '1', mapped_project: null, owner: null, defect: null, signature: 'Fixture failure' }
  const writes = []
  const h = await loadSfcSetup('src/views/quality-intelligence/FailureClusters.vue', {
    '@element-plus/icons-vue': icons,
    '@/utils/api': { default: { get: async path => {
      if (path === '/projects/all/') return { data: [{ id: 1, name: 'Current project', can_write: true }, { id: 2, name: 'Readonly target', can_write: false }] }
      if (path === '/projects/1/members/') return { data: [{ id: 7, username: 'alice' }] }
      if (path === '/defects/defects/') return { data: { count: 1, results: [{ id: 8, title: 'Existing checkout defect' }] } }
      return { data: {} }
    } } },
    '@/api/quality-intelligence': {
      getQualityFailureClusters: async () => ({ data: { count: 1, results: [row] } }),
      getQualityFailureClusterHistory: async () => { throw new Error('Unexpected detail request') },
      assignQualityFailureCluster: async (id, data) => { writes.push(['owner', id, plain(data)]); return { data: { ...row, owner: data.owner_id, owner_name: 'alice' } } },
      createQualityFailureDefect: async () => { throw new Error('An existing defect must be linked') },
      linkQualityFailureDefect: async (id, data) => { writes.push(['link', id, plain(data)]); return { data: { ...row, owner: 7, defect: data.defect_id, defect_title: 'Existing checkout defect' } } },
      mapQualityFailureClusterProject: async (id, data) => ({ data: { ...row, mapped_project: data.project_id } })
    }
  })
  t.after(h.dispose)
  await h.mount()
  await h.state.openAction(row)
  assert.equal(h.state.actionForm.project_id, 1)
  assert.deepEqual(plain(h.state.ownerOptions.value).map(user => user.username), ['alice'])
  assert.deepEqual(plain(h.state.defectOptions.value).map(defect => defect.title), ['Existing checkout defect'])
  assert.deepEqual(plain(h.state.projectOptions.value).map(project => project.id), [1])
  h.state.actionForm.owner_id = 7
  await h.state.assignOwner()
  h.state.actionForm.defect_id = 8
  await h.state.linkDefect()
  assert.deepEqual(writes, [['owner', 3, { owner_id: 7 }], ['link', 3, { defect_id: 8 }]])
})
