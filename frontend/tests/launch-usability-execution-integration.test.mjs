import assert from 'node:assert/strict'
import test from 'node:test'
import { reactive, ref, nextTick } from 'vue'
import { loadSfcSetup, deferred, plain } from './helpers/sfc-setup.mjs'
import * as workflows from '../src/utils/execution-workflows.mjs'
const planForm = await import('../src/views/executions/plan-form.mjs').catch(() => ({}))
const turn = async () => { await nextTick(); await new Promise(resolve => setImmediate(resolve)) }

async function planPage(t, get, query = {}) {
  const router = { currentRoute: ref({ query }), push() {} }
  const h = await loadSfcSetup('src/views/executions/ExecutionListView.vue', {
    '@/utils/api': { default: { get, post: async () => ({ data: {} }), put: async () => ({ data: {} }) } },
    '@/utils/execution-workflows.mjs': workflows,
    './plan-form.mjs': planForm,
    'vue-router': { useRouter: () => router },
    '@element-plus/icons-vue': { Plus: {}, Delete: {} },
  }, { URLSearchParams })
  t.after(h.dispose)
  return h
}

test('plan project changes clear versions which no longer cover all selected projects', async t => {
  const h = await planPage(t, async () => ({ data: { results: [] } }))
  h.state.versions.value = [
    { id: 1, projects: [{ id: 10 }] },
    { id: 2, projects: [{ id: 10 }, { id: 20 }] },
  ]
  h.state.newPlanForm.projects = [10, 20]
  h.state.newPlanForm.version = 1
  h.state.newPlanForm.testcases = [7]
  await h.state.handleProjectChange('create', [10, 20])
  assert.equal(h.state.newPlanForm.version, null)
  assert.deepEqual(plain(h.state.newPlanForm.testcases), [])
  assert.deepEqual(h.state.createPlanVersions.value.map(row => row.id), [2])
})

test('suite handoff prefills the real project and only its currently available case IDs', async t => {
  const h = await planPage(t, async path => {
    if (path === '/testsuites/9/') return { data: {
      id: 9, name: 'Release suite', project: { id: 10, can_write: true },
      suite_cases: [{ testcase_id: 8 }, { testcase_id: 4 }, { testcase_id: 99 }],
    } }
    if (path.startsWith('/executions/plans/eligible-assignees/')) return { data: [] }
    if (path.startsWith('/executions/plans/testcases_by_projects/')) return { data: { results: [{ id: 4 }, { id: 8 }] } }
    throw new Error(`Unexpected fixture path ${path}`)
  }, { suite_id: '9' })
  h.state.projects.value = [{ id: 10, name: 'Project 10', can_write: true }]
  await h.state.prefillPlanFromSuite()
  assert.equal(h.state.isCreatePlanDialogOpen.value, true)
  assert.deepEqual(plain(h.state.newPlanForm.projects), [10])
  assert.deepEqual(new Set(h.state.newPlanForm.testcases), new Set([4, 8]))
  assert.match(h.state.newPlanForm.name, /Release suite/)
})

test('plan project choices include the full paginated readable set', async t => {
  const projects = Array.from({ length: 205 }, (_, index) => ({ id: index + 1, name: `Project ${index + 1}`, can_write: true }))
  const h = await planPage(t, async (path, options = {}) => {
    if (path !== '/projects/') return { data: { results: [], count: 0, next: null } }
    const { page = 1, page_size = 20 } = options.params || {}
    const start = (page - 1) * page_size
    return { data: { results: projects.slice(start, start + page_size), count: projects.length, next: start + page_size < projects.length ? `?page=${page + 1}` : null } }
  })
  await h.state.fetchBasicData()
  assert.equal(h.state.projects.value.length, 205)
  assert.equal(h.state.projects.value.at(-1).id, 205)
})

async function taskPage(t) {
  const navigations = [], retries = []
  const methods = Object.fromEntries(['cancelExecutionJob', 'createExecutionJob', 'dispatchExecutionJob', 'getExecutionJobTimeline', 'listExecutionJobs', 'listExecutionProjects', 'listExecutionSourceBindings', 'getExecutionSourceCatalogItem'].map(key => [key, async () => ({ data: { results: [], count: 0 } })]))
  const h = await loadSfcSetup('src/views/executions/TaskCenter.vue', {
    '@/api/executions': { ...methods, retryExecutionJob: async id => { retries.push(id); return { data: {} } } },
    '@/utils/execution-workflows.mjs': workflows,
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, getSessionGeneration: () => 1 }) },
    '@element-plus/icons-vue': { DocumentCopy: {}, Plus: {}, Refresh: {}, Search: {} },
    'vue-router': { useRouter: () => ({ push: target => navigations.push(plain(target)) }) },
  }, { window: { localStorage: { getItem: () => null, setItem() {}, removeItem() {} } }, setInterval: () => 1, clearInterval() {}, AbortController })
  t.after(h.dispose)
  return { ...h, navigations, retries }
}

test('job retry is blocked without current executor readiness and its failure review carries the job', async t => {
  const h = await taskPage(t)
  const blocked = { id: 7, status: 'failed', can_write: true, executor_status: 'unsupported', execution_supported: false }
  assert.equal(h.state.canRetry(blocked), false)
  await h.state.retryJob(blocked)
  assert.deepEqual(h.retries, [])
  assert.equal(h.state.canRetry({ ...blocked, executor_status: 'ready', execution_supported: true }), true)
  h.state.openFailureReview(blocked)
  assert.deepEqual(h.navigations, [{ name: 'ExecutionFailureReview', query: { job: '7' } }])
})

async function reviewPage(t, query, get, post = async () => ({ data: {} })) {
  const route = reactive({ query })
  const h = await loadSfcSetup('src/views/executions/FailureReview.vue', {
    'vue-router': { useRoute: () => route },
    '@/utils/api': { default: { get } },
    '@/api/executions.js': {
      getExecutionFailureAnalysis: id => get(`/executions/jobs/${id}/failure-analysis/`),
      getExecutionFailureCases: (id, params) => get(`/executions/jobs/${id}/failure-cases/`, { params }),
      createExecutionFailureSuggestion: (id, signature) => post(`/executions/jobs/${id}/failure-suggestions/`, { signature }),
      saveExecutionFailureReview: (id, data) => post(`/executions/jobs/${id}/failure-review/`, data),
    },
  })
  t.after(h.dispose)
  return { ...h, route }
}
const reviewResponse = path => {
  const id = Number(path.match(/jobs\/(\d+)/)?.[1])
  return path.endsWith('/failure-analysis/')
    ? { data: { job_id: id, ai_available: false, ai_unavailable_reason: 'disabled', clusters: [{ signature: 'fixture', category: 'PRODUCT', case_count: 1, cases: ['case-1'], human_review: { reviewed_case_count: 0, case_count: 1, complete: false, category: '' }, ai_suggestion: null }] } }
    : { data: { id, can_write: true } }
}

test('failure review consumes a job query and preserves read-only feedback access', async t => {
  const requested = []
  const h = await reviewPage(t, { job: '17' }, async path => { requested.push(path); return reviewResponse(path) })
  await h.mount(); await turn()
  assert.equal(h.state.jobId.value, 17)
  assert.deepEqual(new Set(requested), new Set(['/executions/jobs/17/', '/executions/jobs/17/failure-analysis/']))
  assert.equal(h.state.currentJobCanWrite.value, true)
  h.state.loadedJob.value.can_write = false
  h.state.openReview(h.state.clusters.value[0])
  assert.equal(h.state.dialogVisible.value, false)
})

test('late failure-analysis responses cannot restore a disposed view', async t => {
  const analysis = deferred()
  const h = await reviewPage(t, { job: '17' }, path => path.endsWith('/failure-analysis/') ? analysis.promise : Promise.resolve(reviewResponse(path)))
  h.dispose()
  analysis.resolve({ data: { clusters: [{ signature: 'too-late' }] } })
  await turn()
  assert.deepEqual(plain(h.state.clusters.value), [])
  assert.equal(h.state.loadedJob.value, null)
})

test('old failure feedback completion cannot close a newer job feedback draft', async t => {
  const saving = deferred()
  const h = await reviewPage(t, { job: '17' }, async path => reviewResponse(path), () => saving.promise)
  await turn()
  h.state.openReview(h.state.clusters.value[0])
  h.state.reviewForm.value.note = 'Note for A'
  const pending = h.state.saveReview()
  h.route.query.job = '18'
  await turn()
  h.state.openReview(h.state.clusters.value[0])
  h.state.reviewForm.value.note = 'Unsaved note for B'
  const messageCount = h.messages.length
  saving.resolve({ data: {} })
  await pending
  assert.equal(h.state.dialogVisible.value, true)
  assert.equal(h.state.reviewForm.value.note, 'Unsaved note for B')
  assert.equal(h.messages.length, messageCount)
})
