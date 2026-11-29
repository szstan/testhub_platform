import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { nextTick, reactive } from 'vue'
import { getBlobApiErrorMessage } from '../src/utils/blob-error-message.mjs'
import * as executionWorkflows from '../src/utils/execution-workflows.mjs'
import { fetchAllApiPages } from '../src/utils/api-test-case-pagination.mjs'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'

const icons = Object.fromEntries([
  'DocumentCopy', 'Plus', 'Refresh', 'Search', 'ArrowDown', 'InfoFilled', 'UploadFilled', 'FolderAdd', 'Check',
].map(name => [name, {}]))
const flush = () => new Promise(resolve => setImmediate(resolve))

async function compileView(path) {
  const source = await readFile(new URL(`../${path}`, import.meta.url), 'utf8')
  const { descriptor, errors } = parse(source, { filename: path })
  assert.deepEqual(errors, [], `${path} parses`)
  compileScript(descriptor, { id: path })
  const template = compileTemplate({ source: descriptor.template.content, filename: path, id: path })
  assert.deepEqual(template.errors, [], `${path} template compiles`)
  return source
}

const testCase = id => ({ id, title: `Case ${id}`, project: { id: 5, name: 'QA', can_write: true } })
const pageRows = (prefix, page, count) => Array.from({ length: Math.min(20, count - (page - 1) * 20) }, (_, index) => ({ id: `${prefix}-${(page - 1) * 20 + index + 1}` }))

async function testcaseDetail(t, api, route = reactive({ params: { id: 1 } })) {
  const h = await loadSfcSetup('src/views/testcases/TestCaseDetail.vue', {
    '@/utils/api': { default: api },
    'vue-router': { useRoute: () => route, useRouter: () => ({ back() {}, push() {} }) },
    dayjs: { default: () => ({ format: value => value }) },
  }, { URL, FormData })
  t.after(h.dispose)
  return { ...h, route }
}

const executionApi = overrides => ({
  cancelExecutionJob: async () => ({ data: {} }),
  createExecutionJob: async () => ({ data: { id: 91 } }),
  dispatchExecutionJob: async () => ({ data: { receipt: { status: 'running' } } }),
  getExecutionJobTimeline: async id => ({ data: { job: { id, status: 'running' } } }),
  listExecutionJobs: async () => ({ data: { results: [], count: 0 } }),
  listExecutionProjects: async () => ({ data: { results: [], count: 0 } }),
  listExecutionSourceBindings: async () => ({ data: { results: [], count: 0 } }),
  listExecutionSourceCatalog: async () => ({ data: { sources: [] } }),
  getExecutionSourceCatalogItem: async () => ({ data: {} }),
  retryExecutionJob: async () => ({ data: {} }),
  ...overrides,
})

async function taskCenter(t, apis) {
  const h = await loadSfcSetup('src/views/executions/TaskCenter.vue', {
    '@/api/executions': apis,
    '@/utils/execution-workflows.mjs': executionWorkflows,
    '@/stores/user': { useUserStore: () => ({ user: { id: 4 }, getSessionGeneration: () => 1 }) },
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
  }, {
    window: { localStorage: { getItem: () => null, setItem() {}, removeItem() {} } },
    AbortController,
    setInterval: () => 1,
    clearInterval() {},
  })
  t.after(h.dispose)
  return h
}

async function sourceBindings(t, apis) {
  const h = await loadSfcSetup('src/views/executions/SourceBindings.vue', {
    '@/api/executions': {
      createExecutionSourceBinding: async () => ({ data: {} }),
      disableExecutionSourceBinding: async () => ({ data: {} }),
      updateExecutionSourceBinding: async () => ({ data: {} }),
      ...apis,
    },
  })
  t.after(h.dispose)
  return h
}

function blobApiError(message) {
  return Object.assign(new Error('Request failed'), {
    response: { data: new Blob([JSON.stringify({ error: message, record_id: 12, field: 'answer', limit: 32767 })], { type: 'application/json' }) },
  })
}

test('testcase detail requests independent 20-row history pages and bounds snapshot rendering', async t => {
  const historyCalls = []
  const api = {
    get: async (path, config = {}) => {
      if (path === '/testcases/1/') return { data: testCase(1) }
      if (path.endsWith('/comments/') || path === '/executions/testcase-revisions/') {
        historyCalls.push({ path, params: config.params })
        const prefix = path.endsWith('/comments/') ? 'comment' : 'revision'
        const page = config.params?.page || 1
        return { data: { count: 45, next: page < 3 ? `?page=${page + 1}` : null, results: pageRows(prefix, page, 45) } }
      }
      if (path.endsWith('/attachments/')) return { data: { results: [] } }
      throw new Error(`Unexpected GET ${path}`)
    },
    post: async () => ({ data: {} }),
  }
  const h = await testcaseDetail(t, api)
  await h.mount()

  const revisionCalls = historyCalls.filter(call => call.path.includes('testcase-revisions'))
  const commentCalls = historyCalls.filter(call => call.path.endsWith('/comments/'))
  assert.equal(revisionCalls.length, 1, 'revision history should not drain later pages')
  assert.equal(commentCalls.length, 1, 'comments should not drain later pages')
  assert.equal(revisionCalls[0].params.page_size, 20)
  assert.equal(commentCalls[0].params.page_size, 20)
  assert.equal(h.state.revisions.value.length, 20)
  assert.equal(h.state.comments.value.length, 20)
  assert.equal(h.state.revisionPage.total, 45)
  assert.equal(h.state.commentPage.total, 45)

  h.state.revisionPage.page = 2
  h.state.commentPage.page = 3
  await Promise.all([h.state.fetchRevisions(), h.state.fetchComments()])
  assert.ok(historyCalls.some(call => call.path.includes('testcase-revisions') && call.params.page === 2))
  assert.ok(historyCalls.some(call => call.path.endsWith('/comments/') && call.params.page === 3))

  const formatted = h.state.formatSnapshot({ body: 'x'.repeat(9000) })
  assert.ok(formatted.length <= 4100)
  assert.match(formatted, /truncated/i)
})

test('testcase detail fences history responses when the route changes', async t => {
  const oldRevisions = deferred()
  const oldComments = deferred()
  const api = {
    get: async (path, config = {}) => {
      if (path === '/testcases/1/') return { data: testCase(1) }
      if (path === '/testcases/2/') return { data: testCase(2) }
      if (path === '/executions/testcase-revisions/') {
        if (config.params.test_case === 1) return oldRevisions.promise
        return { data: { count: 1, results: [{ id: 'revision-2' }] } }
      }
      if (path.endsWith('/comments/')) {
        if (path.startsWith('/testcases/1/')) return oldComments.promise
        return { data: { count: 1, results: [{ id: 'comment-2' }] } }
      }
      if (path.endsWith('/attachments/')) return { data: { results: [] } }
      throw new Error(`Unexpected GET ${path}`)
    },
  }
  const route = reactive({ params: { id: 1 } })
  const h = await testcaseDetail(t, api, route)
  const firstLoad = h.mount()
  await flush()

  route.params.id = 2
  await nextTick()
  await flush()
  assert.equal(h.state.testcase.value?.id, 2)
  assert.equal(h.state.revisions.value[0]?.id, 'revision-2')
  assert.equal(h.state.comments.value[0]?.id, 'comment-2')

  oldRevisions.resolve({ data: { count: 1, results: [{ id: 'revision-1' }] } })
  oldComments.resolve({ data: { count: 1, results: [{ id: 'comment-1' }] } })
  await firstLoad
  assert.equal(h.state.testcase.value?.id, 2)
  assert.equal(h.state.revisions.value[0]?.id, 'revision-2')
  assert.equal(h.state.comments.value[0]?.id, 'comment-2')
})

test('scheduled task resource collections load only when the form opens and retain every option page', async t => {
  const calls = []
  const requests = Array.from({ length: 201 }, (_, index) => ({ id: index + 1, name: `Request ${index + 1}` }))
  const h = await loadSfcSetup('src/views/api-testing/ScheduledTasks.vue', {
    '@/utils/api': { default: { get: async (path, { params } = {}) => {
      calls.push({ path, params })
      if (path === '/api-testing/requests/') {
        const page = params.page || 1
        const start = (page - 1) * params.page_size
        return { data: { count: requests.length, next: start + params.page_size < requests.length ? '?next' : null, results: requests.slice(start, start + params.page_size) } }
      }
      return { data: [] }
    } } },
    '@/utils/api-test-case-pagination.mjs': { fetchAllApiPages },
    '@/api/api-testing.js': {
      getScheduledTasks: async () => ({ data: { count: 0, results: [] } }),
      createScheduledTask: async () => ({}), updateScheduledTask: async () => ({}),
      deleteScheduledTask: async () => ({}), runScheduledTask: async () => ({}), getExecutionLogs: async () => ({}),
    },
    '@element-plus/icons-vue': icons,
  })
  t.after(h.dispose)
  await h.mount()
  assert.equal(calls.length, 0, 'mounting the listing should not fetch form-only resources')

  await h.state.handleCreateClick()
  assert.equal(h.state.resourceOptionsReady.value, true)
  assert.equal(h.state.apiRequests.value.length, 201)
  assert.deepEqual(calls.filter(call => call.path === '/api-testing/requests/').map(call => call.params.page), [1, 2, 3])
  assert.equal(new Set(calls.map(call => call.path)).size, 4)
})

test('execution project loaders treat raw project arrays as complete and keep paginated support', async t => {
  const rows = Array.from({ length: 201 }, (_, index) => ({ id: index + 1, name: `Project ${index + 1}`, can_write: true }))
  let mode = 'array'
  const taskCalls = []
  const sourceCalls = []
  const listProjects = calls => async params => {
    calls.push(params)
    if (mode === 'array') return { data: rows }
    const start = (params.page - 1) * params.page_size
    return { data: { count: rows.length, results: rows.slice(start, start + params.page_size) } }
  }
  const task = await taskCenter(t, executionApi({ listExecutionProjects: listProjects(taskCalls) }))
  const bindings = await sourceBindings(t, {
    listExecutionProjects: listProjects(sourceCalls),
    listExecutionSourceBindings: async () => ({ data: { count: 0, results: [] } }),
    listExecutionSourceCatalog: async () => ({ data: {} }),
  })

  await Promise.all([task.state.loadRunProjects(), bindings.state.loadProjects()])
  assert.equal(task.state.runProjects.value.length, 201)
  assert.equal(bindings.state.projects.value.length, 201)
  assert.equal(taskCalls.length, 1)
  assert.equal(sourceCalls.length, 1)

  mode = 'pages'
  taskCalls.length = 0
  sourceCalls.length = 0
  await Promise.all([task.state.loadRunProjects(), bindings.state.loadProjects()])
  assert.equal(task.state.runProjects.value.length, 201)
  assert.equal(bindings.state.projects.value.length, 201)
  assert.equal(taskCalls.length, 3)
  assert.equal(sourceCalls.length, 3)
})

test('execution mutation UI and handlers require explicit can_write', async t => {
  const writes = []
  const projects = [{ id: 7, name: 'QA', can_write: false }]
  const binding = { id: 11, project: 7, source_type: 'api', source_id: 'api:suite:8', can_write: false, route_configured: true }
  const task = await taskCenter(t, executionApi({
    listExecutionProjects: async () => ({ data: projects }),
    listExecutionSourceBindings: async () => ({ data: { count: 1, results: [binding] } }),
    cancelExecutionJob: async id => writes.push(['cancel', id]),
    retryExecutionJob: async id => writes.push(['retry', id]),
    createExecutionJob: async data => { writes.push(['create', data]); return { data: { id: 91 } } },
  }))
  await task.mount()
  task.state.runForm.value = { project: 7, source_type: 'api', binding_id: 11 }
  task.state.runBindings.value = [binding]
  task.state.selectedSource.value = { id: binding.source_id }
  assert.equal(task.state.canSubmitRun.value, false)
  assert.equal(task.state.canCancel({ status: 'running' }), false)
  assert.equal(task.state.canRetry({ status: 'failed', can_write: false }), false)
  await task.state.submitExecution()
  await task.state.cancelJob({ id: 91, status: 'running' })
  await task.state.retryJob({ id: 91, status: 'failed' })
  assert.deepEqual(writes, [])

  const source = await sourceBindings(t, {
    listExecutionProjects: async () => ({ data: projects }),
    listExecutionSourceBindings: async () => ({ data: { count: 1, results: [binding] } }),
    listExecutionSourceCatalog: async () => ({ data: {} }),
    createExecutionSourceBinding: async payload => writes.push(['create-binding', payload]),
    updateExecutionSourceBinding: async id => writes.push(['update-binding', id]),
    disableExecutionSourceBinding: async id => writes.push(['disable-binding', id]),
  })
  await source.mount()
  await source.state.openEdit(binding)
  await source.state.save()
  await source.state.disable(binding)
  assert.deepEqual(writes, [])

  const taskSource = await compileView('src/views/executions/TaskCenter.vue')
  const bindingSource = await compileView('src/views/executions/SourceBindings.vue')
  assert.match(taskSource, /const canCancel = row => row\?\.can_write === true/)
  assert.match(taskSource, /const canRetry = row => row\?\.can_write === true/)
  assert.match(bindingSource, /v-for="item in writableProjects"/)
  assert.match(bindingSource, /scope\.row\.can_write === true/)
})

test('artifact href normalization accepts safe relative references and rejects unsafe forms', async () => {
  assert.equal(executionWorkflows.safeArtifactHref('/media/executions/run-1/shot.png'), '/media/executions/run-1/shot.png')
  assert.equal(executionWorkflows.safeArtifactHref('../artifacts/run-1/log.txt'), '../artifacts/run-1/log.txt')
  assert.equal(executionWorkflows.safeArtifactHref('https://artifacts.example.test/run.zip'), 'https://artifacts.example.test/run.zip')
  for (const reference of [
    '//outside.example/file', 'javascript:alert(1)', 'data:text/html,x', 'artifact://run/1',
    'https://user:pass@example.test/file', 'https://example.test/a\\b', '/media/a\\b', '/media/a\nfile',
  ]) assert.equal(executionWorkflows.safeArtifactHref(reference), null, reference)

  const explorer = await compileView('src/views/executions/EvidenceExplorer.vue')
  assert.match(explorer, /safeArtifactHref/)
  assert.doesNotMatch(explorer, /const safeEvidenceHref/)
})

test('batch polling invalidates old same-ID responses and timers across restarts', async t => {
  const first = deferred()
  const second = deferred()
  const pending = [first, second]
  let reads = 0
  const timers = new Map()
  const h = await loadSfcSetup('src/views/llm-judge/BatchJudge.vue', {
    '@/api/llm-judge': {
      createBatchJudge: async () => ({ data: {} }), getBatchProgress: async () => { reads++; return pending.shift().promise },
      getBatchRecords: async () => ({ data: [] }), getBatchList: async () => ({ data: [] }), getRubricList: async () => ({ data: [] }),
      uploadBatchFile: async () => ({ data: {} }), downloadBatchTemplate: async () => {}, pauseBatch: async () => ({ data: {} }),
      resumeBatch: async () => ({ data: {} }), cancelBatch: async () => ({ data: {} }), exportBatchResults: async () => {},
    },
    '@/utils/blob-error-message.mjs': { getBlobApiErrorMessage },
    '@element-plus/icons-vue': icons,
  }, {
    setTimeout: callback => { const id = timers.size + 1; timers.set(id, callback); return id },
    clearTimeout: id => timers.delete(id),
  })
  t.after(h.dispose)
  h.state.currentBatch.value = { id: 7, status: 'running', progress: 0 }
  h.state.startPolling(7)
  await flush()
  h.state.startPolling(7)
  await flush()
  assert.equal(reads, 2)

  second.resolve({ data: { id: 7, status: 'running', progress: 70, scored: 7, total: 10 } })
  await flush()
  assert.equal(h.state.currentBatch.value.progress, 70)
  assert.equal(timers.size, 1)
  first.resolve({ data: { id: 7, status: 'running', progress: 10, scored: 1, total: 10 } })
  await flush()
  assert.equal(h.state.currentBatch.value.progress, 70)
  assert.equal(timers.size, 1)

  const oldTimer = [...timers.values()][0]
  h.state.stopPolling()
  oldTimer()
  await flush()
  assert.equal(reads, 2, 'a callback from a stopped generation cannot issue another progress request')
})

test('History and Batch Judge show backend errors returned as Blob JSON', async t => {
  const history = await loadSfcSetup('src/views/llm-judge/HistoryList.vue', {
    '@/api/llm-judge': {
      getRecordList: async () => ({ data: { results: [], count: 0 } }),
      exportJudgeRecords: async () => { throw blobApiError('Answer exceeds XLSX cell limit (32767 characters)') },
    },
    '@/utils/blob-error-message.mjs': { getBlobApiErrorMessage },
  })
  t.after(history.dispose)
  await history.state.exportData()
  assert.equal(history.messages.at(-1)?.text, 'Answer exceeds XLSX cell limit (32767 characters)')

  const batch = await loadSfcSetup('src/views/llm-judge/BatchJudge.vue', {
    '@/api/llm-judge': {
      createBatchJudge: async () => ({ data: {} }), getBatchProgress: async () => ({ data: {} }), getBatchRecords: async () => ({ data: [] }),
      getBatchList: async () => ({ data: [] }), getRubricList: async () => ({ data: [] }), uploadBatchFile: async () => ({ data: {} }),
      downloadBatchTemplate: async () => {}, pauseBatch: async () => ({ data: {} }), resumeBatch: async () => ({ data: {} }),
      cancelBatch: async () => ({ data: {} }), exportBatchResults: async () => { throw blobApiError('Answer exceeds XLSX cell limit (32767 characters)') },
    },
    '@/utils/blob-error-message.mjs': { getBlobApiErrorMessage },
    '@element-plus/icons-vue': icons,
  })
  t.after(batch.dispose)
  await batch.state.downloadBatchResults({ id: 9 })
  assert.equal(batch.messages.at(-1)?.text, 'Answer exceeds XLSX cell limit (32767 characters)')
})

test('all changed Vue views parse and compile', async () => {
  for (const path of [
    'src/views/testcases/TestCaseDetail.vue', 'src/views/api-testing/ScheduledTasks.vue',
    'src/views/executions/TaskCenter.vue', 'src/views/executions/SourceBindings.vue',
    'src/views/executions/EvidenceExplorer.vue', 'src/views/llm-judge/BatchJudge.vue',
    'src/views/llm-judge/HistoryList.vue',
  ]) await compileView(path)
})
