import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import {
  buildPlanRules,
  clearExecutionRequest,
  copyArtifactReference,
  createOrResumeExecutionRequest,
  executionRequestFingerprint,
  safeArtifactHref,
  saveExecutionJobId,
  shouldPollExecutionTimeline,
} from '../src/utils/execution-workflows.mjs'

const frontend = join(dirname(fileURLToPath(import.meta.url)), '..')
const readFrontend = path => readFile(join(frontend, path), 'utf8')

const validateRule = (rule, value) => new Promise(resolve => {
  rule.validator(null, value, error => resolve(error || null))
})

test('edit and create plan forms validate against their own project selections', async () => {
  const messages = key => key
  const createForm = { projects: [], testcases: [] }
  const editForm = { projects: [4], testcases: [9] }
  const createRules = buildPlanRules(createForm, messages)
  const editRules = buildPlanRules(editForm, messages)
  assert.equal((await validateRule(createRules.testcases[0], [9])).message, 'execution.selectProjectBeforeTestcases')
  assert.equal(await validateRule(editRules.testcases[0], [9]), null)
  editForm.testcases = []
  assert.equal((await validateRule(buildPlanRules(editForm, messages).testcases[0], [])).message, 'execution.testcasesRequired')
})

test('execution request retries reuse a stored key and job id until completion', () => {
  const values = new Map()
  const storage = {
    getItem: key => values.get(key) || null,
    setItem: (key, value) => values.set(key, value),
    removeItem: key => values.delete(key),
  }
  const fingerprint = executionRequestFingerprint({ project: 4, sourceType: 'api', sourceId: 'api:suite:8' })
  let generated = 0
  const first = createOrResumeExecutionRequest(storage, fingerprint, () => `key-${++generated}`)
  const retry = createOrResumeExecutionRequest(storage, fingerprint, () => `key-${++generated}`)
  assert.equal(retry.key, first.key)
  assert.equal(generated, 1)
  const withJob = saveExecutionJobId(storage, retry, 73)
  assert.equal(createOrResumeExecutionRequest(storage, fingerprint).jobId, '73')
  assert.equal(withJob.key, first.key)
  clearExecutionRequest(storage)
  assert.equal(values.size, 0)
})

test('timeline polling stops for a selected terminal job and when the drawer closes', () => {
  assert.equal(shouldPollExecutionTimeline(true, 7, { job: { status: 'running' } }), true)
  assert.equal(shouldPollExecutionTimeline(true, 7, { job: { status: 'unsupported' } }), false)
  assert.equal(shouldPollExecutionTimeline(false, 7, { job: { status: 'running' } }), false)
  assert.equal(shouldPollExecutionTimeline(true, null, { job: { status: 'running' } }), false)
})

test('artifact links allow only credential-free HTTP(S), while unsupported references remain copyable', async () => {
  assert.equal(safeArtifactHref('https://artifacts.example/report.zip'), 'https://artifacts.example/report.zip')
  assert.equal(safeArtifactHref('http://localhost:8080/log.txt'), 'http://localhost:8080/log.txt')
  for (const reference of ['javascript:alert(1)', 'data:text/html,unsafe', 'file:///etc/passwd', 'artifact://run/1', 'urn:testhub:item', 'https://user:pass@example.test/file', 'https://host.test/\nunsafe']) {
    assert.equal(safeArtifactHref(reference), null, reference)
  }
  let copied = ''
  await copyArtifactReference('artifact://run/1', { writeText: async value => { copied = value } })
  assert.equal(copied, 'artifact://run/1')
})

test('execution and report views compile and expose the repaired operator paths', async () => {
  const components = [
    'src/views/executions/TaskCenter.vue',
    'src/views/executions/SourceBindings.vue',
    'src/views/executions/ExecutionListView.vue',
    'src/views/executions/ExecutionDetailView.vue',
    'src/views/executions/EvidenceExplorer.vue',
    'src/views/reports/AiTestReport.vue',
  ]
  const sources = new Map()
  for (const component of components) {
    const source = await readFrontend(component)
    const { descriptor, errors } = parse(source, { filename: component })
    assert.deepEqual(errors, [], `${component} SFC parse`)
    const script = descriptor.scriptSetup ? compileScript(descriptor, { id: component }).content : ''
    const template = compileTemplate({ source: descriptor.template.content, filename: component, id: component }).code
    assert.ok(script && template, `${component} compiled`)
    sources.set(component, source)
  }

  const taskCenter = sources.get('src/views/executions/TaskCenter.vue')
  assert.match(taskCenter, /createExecutionJob/)
  assert.match(taskCenter, /dispatchExecutionJob/)
  assert.match(taskCenter, /createOrResumeExecutionRequest/)
  assert.match(taskCenter, /shouldPollExecutionTimeline/)
  assert.match(taskCenter, /getExecutionSourceCatalogItem/)

  const bindings = sources.get('src/views/executions/SourceBindings.vue')
  assert.match(bindings, /listExecutionSourceCatalog/)
  assert.doesNotMatch(bindings, /<el-input(?:-number)?\b[^>]*v-model="form\.source_id"/)
  assert.doesNotMatch(bindings, /<el-input(?:-number)?\b[^>]*v-model="form\.source_project_id"/)
  assert.match(bindings, /<el-select\s+v-model="form\.source_id"/)
  assert.match(bindings, /<el-select\s+v-model="form\.source_project_id"/)

  const detail = sources.get('src/views/executions/ExecutionDetailView.vue')
  assert.match(detail, /actual_result/)
  assert.match(detail, /defects/)

  const report = sources.get('src/views/reports/AiTestReport.vue')
  assert.match(report, /exportTestReport/)
  assert.match(report, /URL\.createObjectURL/)

  const api = await readFrontend('src/api/executions.js')
  assert.match(api, /getExecutionSourceCatalog/)
  const reportApi = await readFrontend('src/api/reports.js')
  assert.match(reportApi, /exportTestReport/)
})
