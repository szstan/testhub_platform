import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import * as elementPlusIcons from '@element-plus/icons-vue'
import { fetchAllApiPages } from '../src/utils/api-test-case-pagination.mjs'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const componentPath = 'src/views/executions/ExecutionDetailView.vue'
const iconNames = ['Delete', 'Clock', 'Check', 'Stamp', 'FolderOpened']
const icons = Object.fromEntries(iconNames.map(name => {
  assert.ok(elementPlusIcons[name], `Element Plus exports ${name}`)
  return [name, elementPlusIcons[name]]
}))

const makeCase = (id, values = {}) => ({
  id,
  testcase: `Case ${id}`,
  status: 'passed',
  comments: 'existing comment',
  actual_result: 'existing result',
  defects: [41],
  ...values,
})

const makePlan = ({ canWrite = true, cases = [makeCase(501)], projectId = 41 } = {}) => ({
  id: 91,
  name: 'Legacy plan',
  projects: ['Project 41'],
  test_runs: [{
    id: 92,
    name: 'Legacy run',
    project_id: projectId,
    can_write: canWrite,
    progress: { progress: 100, total: cases.length, tested: cases.length, passed: cases.length, failed: 0, blocked: 0, untested: 0 },
    run_cases: cases,
  }],
})

const flushPromises = async () => {
  await Promise.resolve()
  await Promise.resolve()
  await new Promise(resolve => setImmediate(resolve))
}

async function createMountedView({ plan = makePlan(), getDefects, getHistory, patch, deleteCase, confirm } = {}) {
  const source = await readFile(new URL(`../${componentPath}`, import.meta.url), 'utf8')
  const { descriptor, errors } = parse(source, { filename: componentPath })
  assert.deepEqual(errors, [], 'SFC parses')
  compileScript(descriptor, { id: componentPath })
  const compiledTemplate = compileTemplate({ source: descriptor.template.content, filename: componentPath, id: componentPath })
  assert.deepEqual(compiledTemplate.errors, [], 'SFC template compiles')

  let serverPlan = plain(plan)
  const calls = { get: [], patch: [], delete: [] }
  const api = {
    async get(path, config = {}) {
      calls.get.push({ path, config })
      if (path === '/executions/plans/91/') return { data: plain(serverPlan) }
      if (path === '/defects/defects/') {
        if (getDefects) return getDefects(config, calls)
        return { data: { count: 0, results: [] } }
      }
      if (path.startsWith('/executions/run_cases/') && path.endsWith('/history/')) {
        return { data: getHistory ? getHistory(path) : [] }
      }
      throw new Error(`Unexpected GET ${path}`)
    },
    async patch(path, payload) {
      calls.patch.push({ path, payload: plain(payload) })
      if (patch) return patch(path, payload, calls)
      const id = Number(path.match(/run_cases\/(\d+)\//)?.[1])
      for (const run of serverPlan.test_runs) {
        const row = run.run_cases.find(item => item.id === id)
        if (row) {
          Object.assign(row, plain(payload))
          return { data: plain(row) }
        }
      }
      throw new Error(`Unknown run case in ${path}`)
    },
    async delete(path) {
      calls.delete.push(path)
      if (deleteCase) return deleteCase(path)
      return { data: {} }
    },
  }
  const h = await loadSfcSetup(componentPath, {
    '@/utils/api': { default: api },
    '@/utils/api-test-case-pagination.mjs': { fetchAllApiPages },
    '@element-plus/icons-vue': icons,
    'vue-router': { useRoute: () => ({ params: { id: 91 } }) },
  }, { confirm })
  await h.mount()
  await flushPromises()
  return { h, api, calls, getPlan: () => serverPlan, source }
}

const firstRunAndCase = h => [h.state.testPlan.value.test_runs[0], h.state.testPlan.value.test_runs[0].run_cases[0]]

test('single-save snapshots submitted values and leaves a newer in-flight edit dirty', async t => {
  const pending = deferred()
  const { h, calls } = await createMountedView({
    plan: makePlan({ cases: [makeCase(501), makeCase(502)] }),
    patch: () => pending.promise,
  })
  t.after(h.dispose)
  const [run, row] = firstRunAndCase(h)
  const otherRow = run.run_cases[1]
  otherRow.actual_result = 'separate unsaved draft'
  h.state.handlePageChange(run, 3)
  row.actual_result = 'submitted result'

  const saving = h.state.saveRunCase(row, run)
  assert.equal(calls.patch.length, 1)
  assert.deepEqual(calls.patch[0].payload, { status: 'passed', actual_result: 'submitted result' })
  assert.equal(await h.state.saveRunCase(row, run), false, 'duplicate row save is ignored')
  assert.equal(calls.patch.length, 1)

  row.actual_result = 'normalized submitted result'
  pending.resolve({ data: { status: 'passed', actual_result: 'normalized submitted result' } })
  assert.equal(await saving, true)
  assert.equal(row.actual_result, 'normalized submitted result')
  assert.equal(otherRow.actual_result, 'separate unsaved draft')
  assert.equal(h.state.isRowDirty(otherRow), true)
  assert.equal(h.state.currentPageFor(run), 3)
  assert.equal(h.state.savedState.value[row.id].actual_result, 'submitted result')
  assert.equal(h.state.isRowDirty(row), true)
})

test('legacy runs keep independent result pagination state', async t => {
  const plan = makePlan({ cases: Array.from({ length: 12 }, (_, index) => makeCase(501 + index)) })
  plan.test_runs.push({
    id: 93,
    name: 'Short run',
    project_id: 42,
    can_write: true,
    progress: { progress: 100, total: 3, tested: 3, passed: 3, failed: 0, blocked: 0, untested: 0 },
    run_cases: [makeCase(601), makeCase(602), makeCase(603)],
  })
  const { h, source } = await createMountedView({ plan })
  t.after(h.dispose)
  const [longRun, shortRun] = h.state.testPlan.value.test_runs

  h.state.handlePageChange(longRun, 2)
  assert.deepEqual(Array.from(h.state.paginatedCases(longRun.run_cases, longRun), row => row.id), [511, 512])
  assert.equal(h.state.getSerialNumber(0, longRun), 11)
  assert.deepEqual(Array.from(h.state.paginatedCases(shortRun.run_cases, shortRun), row => row.id), [601, 602, 603])
  assert.equal(h.state.currentPageFor(shortRun), 1)

  h.state.handleSizeChange(longRun, 5)
  assert.deepEqual(Array.from(h.state.paginatedCases(longRun.run_cases, longRun), row => row.id), [501, 502, 503, 504, 505])
  assert.equal(h.state.pageSizeFor(longRun), 5)
  assert.equal(h.state.pageSizeFor(shortRun), 10)
  h.state.handlePageChange(longRun, 2)
  assert.deepEqual(Array.from(h.state.paginatedCases(longRun.run_cases, longRun), row => row.id), [506, 507, 508, 509, 510])
  assert.equal(h.state.getSerialNumber(0, longRun), 6)
  assert.deepEqual(Array.from(h.state.paginatedCases(shortRun.run_cases, shortRun), row => row.id), [601, 602, 603])

  assert.match(source, /:data="paginatedCases\(run\.run_cases, run\)"/)
  assert.match(source, /:current-page="currentPageFor\(run\)"/)
  assert.match(source, /:page-size="pageSizeFor\(run\)"/)
})

test('server-normalized values are adopted when the draft still matches the submitted snapshot', async t => {
  const { h } = await createMountedView({
    patch: async () => ({ data: { status: 'passed', actual_result: 'normalized result' } }),
  })
  t.after(h.dispose)
  const [run, row] = firstRunAndCase(h)
  row.actual_result = 'submitted result'

  assert.equal(await h.state.saveRunCase(row, run), true)
  assert.equal(row.actual_result, 'normalized result')
  assert.equal(h.state.savedState.value[row.id].actual_result, 'normalized result')
  assert.equal(h.state.isRowDirty(row), false)
})

test('single-save failure leaves the draft dirty and does not advance saved state', async t => {
  const { h, calls } = await createMountedView({ patch: async () => { throw new Error('denied') } })
  t.after(h.dispose)
  const [run, row] = firstRunAndCase(h)
  row.actual_result = 'unsaved result'
  const baseline = h.state.savedState.value[row.id].actual_result

  assert.equal(await h.state.saveRunCase(row, run), false)
  assert.equal(calls.patch.length, 1)
  assert.equal(h.state.savedState.value[row.id].actual_result, baseline)
  assert.equal(h.state.isRowDirty(row), true)
  assert.equal(h.state.isCaseLocked(row.id), false)
})

test('batch save sends sparse snapshots, blocks duplicate saves, and retains failed rows', async t => {
  const cases = [makeCase(501), makeCase(502, { comments: 'another note' })]
  const { h, calls } = await createMountedView({
    plan: makePlan({ cases }),
    patch: async (path, payload) => {
      if (path.includes('/502/')) throw new Error('case save failed')
      return { data: { status: payload.status, actual_result: payload.actual_result } }
    },
  })
  t.after(h.dispose)
  const run = h.state.testPlan.value.test_runs[0]
  const [first, second] = run.run_cases
  first.actual_result = 'first draft'
  second.actual_result = 'second draft'

  const saving = h.state.saveAllInRun(run)
  assert.equal(h.state.batchRunId.value, run.id)
  assert.equal(await h.state.saveAllInRun(run), false, 'duplicate batch save is ignored')
  assert.equal(await h.state.saveRunCase(second, run), false, 'single save cannot overlap a batch in the same run')
  assert.equal(await saving, false)

  assert.equal(calls.patch.length, 2)
  assert.deepEqual(calls.patch.map(call => call.payload), [
    { status: 'passed', actual_result: 'first draft' },
    { status: 'passed', actual_result: 'second draft' },
  ])
  assert.equal(h.state.isRowDirty(first), false)
  assert.equal(h.state.isRowDirty(second), true)
  assert.equal(h.state.batchRunId.value, null)
  assert.ok(h.messages.some(message => message.type === 'warning' && message.text.startsWith('execution.batchSavePartialSuccess')))
})

test('empty result and defect edits are submitted explicitly and survive a detail reload', async t => {
  const { h, calls, getPlan } = await createMountedView()
  t.after(h.dispose)
  let [run, row] = firstRunAndCase(h)
  row.actual_result = ''
  row.defects = []

  assert.equal(await h.state.saveRunCase(row, run), true)
  assert.deepEqual(calls.patch[0].payload, { status: 'passed', actual_result: '', defects: [] })
  assert.equal(h.state.isRowDirty(row), false)

  await h.state.fetchTestPlan()
  const refreshed = firstRunAndCase(h)
  run = refreshed[0]
  row = refreshed[1]
  assert.equal(row.actual_result, '')
  assert.deepEqual(Array.from(row.defects), [])
  assert.equal(h.state.isRowDirty(row), false)
  assert.equal(getPlan().test_runs[0].run_cases[0].actual_result, '')
})

test('legacy non-array defect values are omitted unless the defect editor changes them', async t => {
  const { h, calls } = await createMountedView({ plan: makePlan({ cases: [makeCase(501, { defects: 'legacy-invalid-value' })] }) })
  t.after(h.dispose)
  const [run, row] = firstRunAndCase(h)
  row.comments = 'update comments only'

  assert.equal(await h.state.saveRunCase(row, run), true)
  assert.equal(row.defects, 'legacy-invalid-value')
  assert.equal(h.state.savedState.value[row.id].defects, 'legacy-invalid-value')
  assert.deepEqual(calls.patch[0].payload, { status: 'passed', comments: 'update comments only' })
})

test('viewer runs expose no writable selection or handlers', async t => {
  let confirmations = 0
  const { h, calls, source } = await createMountedView({
    plan: makePlan({ canWrite: false }),
    confirm: async () => { confirmations++; return true },
  })
  t.after(h.dispose)
  const [run, row] = firstRunAndCase(h)
  row.actual_result = 'attempted viewer edit'
  h.state.handleSelectionChange([row])
  assert.deepEqual(Array.from(h.state.selectedCases.value), [])
  h.state.selectedCases.value = [row]

  assert.equal(await h.state.saveRunCase(row, run), false)
  assert.equal(await h.state.saveAllInRun(run), false)
  await h.state.batchDeleteCases()
  assert.equal(confirmations, 0)
  assert.equal(calls.patch.length, 0)
  assert.equal(calls.delete.length, 0)
  await h.state.viewCaseHistory(row, run)
  assert.equal(h.state.historyDialogVisible.value, true)
  assert.ok(calls.get.some(call => call.path === `/executions/run_cases/${row.id}/history/`))
  assert.match(source, /v-if="run\.can_write === true && dirtyCount\(run\) > 0"/)
  assert.match(source, /v-if="run\.can_write === true && selectedCases\.length > 0"/)
  assert.match(source, /<el-table-column v-if="run\.can_write === true" type="selection"/)
  assert.equal((source.match(/:disabled="run\.can_write !== true"/g) || []).length, 3)
  assert.match(source, /:disabled="run\.can_write !== true \|\| defectLoadingFor\(run\) \|\| defectLoadErrorFor\(run\)"/)
  const actionButtons = source.match(/<div class="action-buttons">([\s\S]*?)<\/div>/)?.[1] || ''
  assert.match(actionButtons, /v-if="run\.can_write === true"[\s\S]*?@click="saveRunCase\(scope\.row, run\)"/)
  const historyButton = actionButtons.match(/<el-button(?=[^>]*@click="viewCaseHistory)[^>]*>/)?.[0] || ''
  assert.ok(historyButton)
  assert.doesNotMatch(historyButton, /v-if=/)
})

test('defect options retry in project scope and history resolves defect labels', async t => {
  const defectRequests = []
  let requestCount = 0
  const { h, calls } = await createMountedView({
    getDefects: async config => {
      defectRequests.push(config.params)
      requestCount++
      if (requestCount === 1) throw new Error('temporary defect API failure')
      if (config.params.page === 1) {
        return { data: { count: 3, next: '/defects/defects/?page=2', results: [
          { id: 41, project_id: 41, code: 'BUG-41', title: 'Login result mismatch' },
        ] } }
      }
      return { data: { count: 3, next: null, results: [
        { id: 42, project_id: 42, code: 'BUG-42', title: 'Other project defect' },
        { id: 43, project_id: 41, code: 'BUG-43', title: 'Session expires early' },
      ] } }
    },
    getHistory: () => [{
      status: 'failed',
      comments: 'failed on retry',
      actual_result: 'Observed a server error',
      defects: [41],
      executed_by: { username: 'tester' },
      executed_at: '2026-11-29T10:00:00Z',
    }],
  })
  t.after(h.dispose)
  const [run, row] = firstRunAndCase(h)

  assert.equal(h.state.defectLoadErrorFor(run), true)
  assert.equal(h.state.defectLoadingFor(run), false)
  assert.deepEqual(defectRequests[0], { project: 41, page: 1, page_size: 100 })

  await h.state.retryDefectOptions(run)
  assert.equal(h.state.defectLoadErrorFor(run), false)
  assert.deepEqual(h.state.defectOptionsFor(run).map(defect => defect.id), [41, 43])
  assert.equal(h.state.defectOptionLabel(h.state.defectOptionsFor(run)[0]), 'BUG-41 · Login result mismatch')
  assert.deepEqual(defectRequests.slice(1).map(params => params.project), [41, 41])
  assert.deepEqual(defectRequests.slice(1).map(params => params.page), [1, 2])

  await h.state.viewCaseHistory(row, run)
  assert.equal(h.state.currentCaseHistory.value[0].actual_result, 'Observed a server error')
  assert.equal(h.state.formatDefectHistory(h.state.currentCaseHistory.value[0].defects), 'BUG-41 · Login result mismatch')
  assert.equal(h.state.formatDefectHistory('legacy-invalid-value'), '-')
  assert.equal(calls.get.filter(call => call.path === '/executions/run_cases/501/history/').length, 1)
})
