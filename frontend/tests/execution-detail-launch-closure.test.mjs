import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'
import * as executionWorkflows from '../src/utils/execution-workflows.mjs'

const icons = Object.fromEntries(['Plus', 'Delete', 'Refresh', 'DocumentCopy', 'Collection', 'Document', 'CircleCheck', 'Warning', 'Download'].map(name => [name, {}]))

const validateRule = (rule, value) => new Promise(resolve => {
  rule.validator(null, value, error => resolve(error || null))
})

const compileView = async (path, source) => {
  const { descriptor, errors } = parse(source, { filename: path })
  assert.deepEqual(errors, [], `${path} parses`)
  compileScript(descriptor, { id: path })
  const template = compileTemplate({ source: descriptor.template.content, filename: path, id: path })
  assert.deepEqual(template.errors, [], `${path} template compiles`)
}

test('editing an existing plan validates its own project and testcase state', async t => {
  const updates = []
  const plan = {
    id: 21,
    name: 'Existing plan',
    description: '',
    projects: ['Project One'],
    project_ids: [5],
    version: null,
    testcases: [{ id: 301 }],
    assignees: [],
    is_active: true,
  }
  const api = {
    get: async path => {
      if (path === '/executions/plans/21/') return { data: plan }
      if (path.startsWith('/executions/plans/testcases_by_projects/')) return { data: { results: [{ id: 301, title: 'Existing case' }] } }
      return { data: { results: [] } }
    },
    put: async (...args) => { updates.push(args); return { data: plan } },
  }
  const path = 'src/views/executions/ExecutionListView.vue'
  const h = await loadSfcSetup(path, {
    '@/utils/api': { default: api },
    '@/utils/execution-workflows.mjs': executionWorkflows,
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
  }, { URLSearchParams })
  t.after(h.dispose)
  await compileView(path, await readFile(new URL(`../${path}`, import.meta.url), 'utf8'))

  h.state.projects.value = [{ id: 5, name: 'Project One', can_write: true }]
  await h.state.editPlan({ id: plan.id })
  assert.equal(h.state.newPlanForm.projects.length, 0)
  assert.deepEqual(Array.from(h.state.editPlanForm.projects), [5])
  assert.deepEqual(Array.from(h.state.editPlanForm.testcases), [301])

  h.state.editPlanFormRef.value = {
    validate: async () => {
      const error = await validateRule(h.state.editPlanRules.value.testcases[0], h.state.editPlanForm.testcases)
      if (error) throw error
      return true
    },
  }
  await h.state.updatePlan()

  assert.equal(updates.length, 1)
  assert.equal(updates[0][0], '/executions/plans/21/')
  assert.deepEqual(Array.from(updates[0][1].projects), [5])
  assert.deepEqual(Array.from(updates[0][1].testcases), [301])
})

const reportHarness = async (exporter, environment) => loadSfcSetup('src/views/reports/AiTestReport.vue', {
  'vue-router': { useRouter: () => ({ push() {} }) },
  '@element-plus/icons-vue': icons,
  'echarts/core': { use() {}, init() { return {} } },
  'echarts/charts': { BarChart: {}, LineChart: {}, PieChart: {} },
  'echarts/components': { GridComponent: {}, LegendComponent: {}, TooltipComponent: {} },
  'echarts/renderers': { CanvasRenderer: {} },
  '@/utils/api': { default: { get: async () => ({ data: { results: [] } }) } },
  '@/api/reports': { exportTestReport: exporter },
}, environment)

const downloadEnvironment = () => {
  const downloads = []
  const revocations = []
  const delayed = []
  let objectUrlCount = 0
  const URL = {
    createObjectURL: blob => {
      assert.ok(blob)
      objectUrlCount += 1
      return `blob:report-${objectUrlCount}`
    },
    revokeObjectURL: value => revocations.push(value),
  }
  const body = {
    appendChild: node => { node.parentNode = body },
    removeChild: node => { node.parentNode = null },
  }
  const document = {
    body,
    createElement: tag => {
      assert.equal(tag, 'a')
      return {
        style: {},
        click() { downloads.push({ href: this.href, download: this.download }) },
      }
    },
  }
  const window = {
    URL,
    setTimeout: (callback, delay) => { delayed.push({ callback, delay }) },
    addEventListener() {},
    removeEventListener() {},
  }
  return { URL, window, document, downloads, revocations, delayed }
}

test('report export downloads a filtered CSV blob and releases its object URL', async t => {
  const environment = downloadEnvironment()
  const requests = []
  const h = await reportHarness(async params => {
    requests.push(params)
    return {
      data: { size: 42, type: 'text/csv' },
      headers: { 'content-disposition': "attachment; filename*=UTF-8''testhub-report-20261129.csv" },
    }
  }, environment)
  t.after(h.dispose)
  const path = 'src/views/reports/AiTestReport.vue'
  await compileView(path, await readFile(new URL(`../${path}`, import.meta.url), 'utf8'))

  h.state.filters.project = 7
  h.state.filters.days = 14
  assert.equal(await h.state.exportReport(), true)
  assert.equal(requests.length, 1)
  assert.equal(requests[0].days, 14)
  assert.equal(requests[0].project, 7)
  assert.deepEqual(environment.downloads, [{ href: 'blob:report-1', download: 'testhub-report-20261129.csv' }])
  assert.equal(h.state.exporting.value, false)
  assert.equal(environment.delayed.length, 1)
  assert.equal(environment.delayed[0].delay, 1000)
  environment.delayed[0].callback()
  assert.deepEqual(environment.revocations, ['blob:report-1'])
  assert.equal(h.messages.some(message => message.type === 'success'), false)
})

test('report export failure does not claim success or create a download', async t => {
  const environment = downloadEnvironment()
  const h = await reportHarness(async () => { throw new Error('Export request failed') }, environment)
  t.after(h.dispose)

  assert.equal(await h.state.exportReport(), false)
  assert.deepEqual(environment.downloads, [])
  assert.equal(h.messages.some(message => message.type === 'success'), false)
  assert.equal(h.messages.at(-1)?.text, 'Export request failed')
  assert.equal(h.state.exporting.value, false)
})

test('evidence SFC opens safe absolute and relative references and retains private references as copy-only', async t => {
  const copied = []
  const path = 'src/views/executions/EvidenceExplorer.vue'
  const h = await loadSfcSetup(path, {
    '@/api/executions': { getExecutionEvidenceExplorer: async () => ({ data: { execution_artifacts: [], quality_evidence: [] } }) },
    '@/utils/execution-workflows.mjs': {
      ...executionWorkflows,
      copyArtifactReference: async value => copied.push(value),
    },
    '@element-plus/icons-vue': icons,
    'vue-router': { useRoute: () => ({ query: {} }) },
  }, { navigator: { clipboard: { writeText: async value => copied.push(value) } }, URL })
  t.after(h.dispose)
  await compileView(path, await readFile(new URL(`../${path}`, import.meta.url), 'utf8'))

  assert.equal(executionWorkflows.safeArtifactHref('https://artifacts.example.test/run/1.zip'), 'https://artifacts.example.test/run/1.zip')
  assert.equal(executionWorkflows.safeArtifactHref('/media/executions/run-1/shot.png'), '/media/executions/run-1/shot.png')
  assert.equal(executionWorkflows.safeArtifactHref('../artifacts/run-1/log.txt'), '../artifacts/run-1/log.txt')
  for (const value of ['javascript:alert(1)', 'data:text/html,unsafe', 'artifact://run/1', 'urn:testhub:item', '//outside.example.test/file', 'https://user:pass@example.test/file', '/media/a\\b', '/media/a\nfile']) {
    assert.equal(executionWorkflows.safeArtifactHref(value), null, value)
  }
  const source = await readFile(new URL(`../${path}`, import.meta.url), 'utf8')
  assert.match(source, /safeArtifactHref\(scope\.row\.uri\)/)
  assert.doesNotMatch(source, /safeEvidenceHref/)
  assert.match(h.state.artifactFallback({ uri: 'artifact://run/1' }), /not a public link/)
  assert.match(h.state.artifactFallback({ availability: 'expired' }), /Expired reference/)
  await h.state.copyReference('artifact://run/1')
  assert.deepEqual(copied, ['artifact://run/1'])
})
