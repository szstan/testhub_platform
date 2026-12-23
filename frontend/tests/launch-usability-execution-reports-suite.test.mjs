import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { test } from 'node:test'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const icons = { Collection: {}, Document: {}, CircleCheck: {}, Warning: {}, Download: {}, Refresh: {}, Plus: {}, Search: {}, Delete: {}, Edit: {}, List: {}, Sort: {} }
const planForm = await import(pathToFileURL(join(frontend, 'src/views/executions/plan-form.mjs'))).catch(() => null)

const sfc = async relativePath => {
  const filename = join(frontend, relativePath)
  const source = await readFile(filename, 'utf8')
  const { descriptor, errors } = parse(source, { filename })
  assert.deepEqual(errors, [], `${relativePath} parses`)
  assert.ok(descriptor.scriptSetup, `${relativePath} has a setup script`)
  compileScript(descriptor, { id: relativePath })
  const template = compileTemplate({ source: descriptor.template.content, filename, id: relativePath })
  assert.deepEqual(template.errors, [], `${relativePath} template compiles`)
  return source
}

test('plan version choices require coverage of every selected project and clear stale versions', () => {
  assert.ok(planForm, 'plan-form module provides testable project/version selection rules')
  const versions = [
    { id: 1, projects: [{ id: 10 }] },
    { id: 2, projects: [{ id: 10 }, { id: 20 }] },
    { id: 3, projects: [{ id: 20 }, { id: 10 }, { id: 30 }] },
  ]
  assert.deepEqual(planForm.filterVersionsForProjects(versions, [10, 20]).map(row => row.id), [2, 3])
  assert.deepEqual(planForm.filterVersionsForProjects(versions, []), [])
  assert.equal(planForm.retainCoveredVersion(1, versions, [10, 20]), null)
  assert.equal(planForm.retainCoveredVersion(2, versions, ['10', '20']), 2)
  const suiteIds = planForm.selectSuiteCaseIds({
    suite_cases: [
      { testcase: { id: 8 } },
      { testcase_id: 4 },
      { testcase: { id: 8 } },
      { testcase_id: 12 },
    ],
  }, [4, 8])
  assert.deepEqual(new Set(suiteIds), new Set([4, 8]))
})

test('execution and manual suite pages compile and bridge suite case IDs into a plan', async () => {
  const execution = await sfc('src/views/executions/ExecutionListView.vue')
  const suites = await sfc('src/views/testsuites/TestSuiteList.vue')
  assert.match(execution, /suite_id/)
  assert.match(execution, /selectSuiteCaseIds\(suite, availableCaseIds\)/)
  assert.match(execution, /planFromSuiteOrderNote/)
  assert.match(execution, /clearPlanValidation\(mode, \['projects', 'version', 'testcases'\]\)/)
  assert.match(suites, /name:\s*['"]Executions['"]|name:\s*['"]Executions['"]/)
  assert.match(suites, /suite_id:\s*String\(row\.id\)/)
  assert.match(suites, /row\.project\?\.can_write/)
})

test('retry requires server-reported executor readiness and failure review consumes its job query', async () => {
  const taskCenter = await sfc('src/views/executions/TaskCenter.vue')
  const failureReview = await sfc('src/views/executions/FailureReview.vue')
  assert.match(taskCenter, /row\?\.can_write === true/)
  assert.match(taskCenter, /row\?\.executor_status === 'ready'/)
  assert.match(taskCenter, /row\?\.execution_supported === true/)
  assert.match(taskCenter, /\['failed', 'blocked', 'cancelled', 'unsupported'\]/)
  assert.match(taskCenter, /name:\s*['"]ExecutionFailureReview['"]/)
  assert.match(taskCenter, /query:\s*\{\s*job:/)
  assert.match(failureReview, /route\.query\.job/)
  assert.match(failureReview, /can_write/)
})

function reportClickBinding(source, labelKey) {
  const { descriptor } = parse(source)
  const matches = []
  const visit = node => {
    if (node.tag === 'el-button' && node.loc.source.includes(labelKey)) matches.push(node)
    for (const child of node.children || []) visit(child)
  }
  visit(descriptor.template.ast)
  assert.equal(matches.length, 1, `one report button for ${labelKey}`)
  const click = matches[0].props.find(prop => prop.type === 7 && prop.name === 'on' && prop.arg?.content === 'click')
  assert.ok(click?.exp?.content, `${labelKey} has a click binding`)
  assert.match(click.exp.content, /^[A-Za-z_$][\w$]*$/, 'navigation binds a setup handler')
  return click.exp.content
}

async function reportView(t) {
  const calls = []
  const h = await loadSfcSetup('src/views/reports/AiTestReport.vue', {
    'vue-router': { useRouter: () => ({ push: route => calls.push(plain(route)) }) },
    '@element-plus/icons-vue': { Collection: {}, Document: {}, CircleCheck: {}, Warning: {}, Download: {} },
    'echarts/core': { use() {} },
    'echarts/charts': { BarChart: {}, LineChart: {}, PieChart: {} },
    'echarts/components': { GridComponent: {}, LegendComponent: {}, TooltipComponent: {} },
    'echarts/renderers': { CanvasRenderer: {} },
    '@/utils/api': { default: { get: async () => ({ data: {} }) } },
    '@/api/reports': { exportTestReport: async () => ({ data: new Blob() }) },
  }, { window: { innerHeight: 1000, addEventListener() {}, removeEventListener() {} } })
  t.after(h.dispose)
  return { h, calls }
}

test('failure cluster history remains visible when project options fail', async t => {
  const h = await loadSfcSetup('src/views/quality-intelligence/FailureClusters.vue', {
    '@element-plus/icons-vue': icons,
    '@/utils/api': { default: { get: async () => { throw new Error('project directory offline') } } },
    '@/api/quality-intelligence': {
      getQualityFailureClusters: async () => ({ data: { count: 1, results: [{ id: 1, source_type: 'API', project_type: 'PROJECT', project_id: '1', signature: 'visible cluster' }] } }),
      getQualityFailureClusterHistory: async () => { throw new Error('Unexpected detail request') },
      assignQualityFailureCluster: async () => ({}), mapQualityFailureClusterProject: async () => ({}),
      createQualityFailureDefect: async () => ({}), linkQualityFailureDefect: async () => ({})
    }
  })
  t.after(h.dispose)
  await h.mount()
  assert.equal(h.state.clusters.value.length, 1)
  assert.ok(h.state.projectOptionsError.value)
  assert.equal(h.state.error.value, '')
})

test('manual report buttons invoke real handlers and navigate to the registered destinations', async t => {
  const report = await sfc('src/views/reports/AiTestReport.vue')
  const { h, calls } = await reportView(t)
  assert.match(report, /legacy|manual|手工|手动/i)
  for (const [label, destination] of [
    ['report.unifiedResultsLink', 'UnifiedTaskCenter'],
    ['report.executionEvidenceLink', 'ExecutionEvidenceExplorer'],
  ]) {
    const handler = reportClickBinding(report, label)
    assert.equal(typeof h.state[handler], 'function')
    await h.state[handler]()
    assert.deepEqual(calls.splice(0), [{ name: destination }])
  }
})

test('report navigation checks reject removed and swapped click wiring despite retained route strings', async t => {
  const report = await sfc('src/views/reports/AiTestReport.vue')
  const removed = report.replace('@click="openUnifiedResults"', '')
  const swapped = report.replace('@click="openUnifiedResults"', '@click="openExecutionEvidence"')
  for (const mutant of [removed, swapped]) {
    assert.match(mutant, /UnifiedTaskCenter/)
    assert.match(mutant, /ExecutionEvidenceExplorer/)
  }
  assert.throws(() => reportClickBinding(removed, 'report.unifiedResultsLink'), /click binding/)
  const { h, calls } = await reportView(t)
  const handler = reportClickBinding(swapped, 'report.unifiedResultsLink')
  await h.state[handler]()
  assert.notDeepEqual(calls, [{ name: 'UnifiedTaskCenter' }])
  assert.deepEqual(calls, [{ name: 'ExecutionEvidenceExplorer' }])
})

test('plan DTO exposes description and active state for create, update, and reopen', async () => {
  const serializer = await readFile(resolve(frontend, '..', 'apps/executions/serializers.py'), 'utf8')
  const planSerializer = serializer.slice(serializer.indexOf('class TestPlanSerializer'), serializer.indexOf('class TestRunCaseSerializer'))
  assert.match(planSerializer, /'description'/)
  assert.match(planSerializer, /'is_active'/)
})
