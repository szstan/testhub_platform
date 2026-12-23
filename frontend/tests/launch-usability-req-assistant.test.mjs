import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const flush = () => new Promise(resolvePromise => setImmediate(resolvePromise))
const assistantIcons = Object.fromEntries([
  'Plus', 'Delete', 'ChatDotRound', 'User', 'Cpu', 'Promotion', 'Loading', 'UserFilled', 'ArrowDown',
].map(name => [name, {}]))

async function loadRequirement(t, { isAdmin = false, api = {} } = {}) {
  const navigations = []
  const h = await loadSfcSetup('src/views/requirement-analysis/RequirementAnalysisView.vue', {
    './RequirementImpactPanel.vue': { default: {} },
    '@/utils/api': { default: { get: async () => ({ data: {} }), ...api } },
    '@/stores/user': { useUserStore: () => ({ user: { id: 7 }, isAdmin }) },
    '@/utils/safe-html.js': { renderSafeMarkdown: value => value },
    xlsx: { utils: {}, writeFile() {} },
  }, {
    FormData,
    window: { location: { origin: 'http://offline.test' } },
    EventSource: class { close() {} },
    setInterval: () => 1,
    clearInterval() {},
    sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  })
  t.after(h.dispose)
  const state = {
    ...h.component.data(),
    $t: key => key,
    $route: { query: {} },
    $router: { push: value => navigations.push(value), replace() {} },
  }
  for (const [name, method] of Object.entries(h.component.methods)) state[name] = method.bind(state)
  for (const [name, getter] of Object.entries(h.component.computed)) {
    Object.defineProperty(state, name, { get: () => getter.call(state), configurable: true })
  }
  return { state, navigations }
}

async function loadGeneratedTaskList(t, get) {
  const h = await loadSfcSetup('src/views/requirement-analysis/GeneratedTestCaseList.vue', {
    '@/utils/api': { default: { get, post: async () => ({ data: {} }), delete: async () => ({ data: {} }) } },
    'element-plus': { ElMessage: { error() {}, success() {}, info() {}, warning() {} } },
    '@/utils/generated-case-adoption.mjs': { buildCaseAdoptionPayload: () => ({}), chunkCaseIds: () => [] },
  }, { confirm: () => true, alert() {}, console: { ...console, error() {} }, URLSearchParams })
  t.after(h.dispose)
  const state = {
    ...h.component.data(),
    $t: key => key,
    $router: { push() {}, resolve: () => ({ href: '/' }) },
  }
  for (const [name, method] of Object.entries(h.component.methods)) state[name] = method.bind(state)
  for (const [name, getter] of Object.entries(h.component.computed)) {
    Object.defineProperty(state, name, { get: () => getter.call(state), configurable: true })
  }
  return state
}

async function loadAssistant(t, api) {
  const h = await loadSfcSetup('src/views/assistant/AssistantView.vue', {
    '@/utils/api': { default: api },
    '@/utils/safe-html': { renderSafeMarkdown: value => value },
    '@/stores/user': { useUserStore: () => ({ user: null, logout() {} }) },
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': assistantIcons,
  }, { console: { ...console, error() {} } })
  t.after(h.dispose)
  return h
}

test('missing generation setup sends ordinary users to an administrator and routes admins to its config page', async t => {
  const ordinary = await loadRequirement(t, { isAdmin: false })
  ordinary.state.configStatus = {
    writer_model: { configured: true, enabled: true },
    writer_prompt: { configured: false, enabled: false },
  }
  ordinary.state.goToConfig()
  assert.deepEqual(ordinary.navigations, [])

  const admin = await loadRequirement(t, { isAdmin: true })
  admin.state.configStatus = {
    writer_model: { configured: true, enabled: true },
    writer_prompt: { configured: false, enabled: false },
  }
  admin.state.goToConfig()
  assert.deepEqual(admin.navigations, ['/configuration/prompt-config'])

  const source = await readFile(resolve(frontend, 'src/views/requirement-analysis/RequirementAnalysisView.vue'), 'utf8')
  assert.match(source, /v-if="!configReady && isAdmin"/)
  assert.match(source, /v-else-if="!configReady" class="field-hint" role="status"/)
  assert.match(source, /requirementAnalysis\.contactAdministrator/)
})

test('generated-task statistics use the scoped aggregate endpoint instead of downloading task rows', async t => {
  const calls = []
  const statsResponse = deferred()
  const state = await loadGeneratedTaskList(t, async (url, config) => {
    calls.push({ url, config })
    if (url === '/requirement-analysis/testcase-generation/statistics/') return statsResponse.promise
    return { data: { results: Array.from({ length: 100 }, () => ({ status: 'completed' })), count: 137 } }
  })
  state.selectedStatus = 'revising'
  state.allStats = { total: 99, completed: 99, running: 0, failed: 0 }

  const loadingStats = state.loadAllStats()
  assert.equal(state.statsLoading, true)
  statsResponse.resolve({ data: { total: 137, completed: 100, running: 21, failed: 16, revising: 5 } })
  await loadingStats

  assert.equal(state.statsLoading, false)
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, '/requirement-analysis/testcase-generation/statistics/')
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0].config.params)), { status: 'revising' })
  assert.deepEqual(JSON.parse(JSON.stringify(state.allStats)), {
    total: 137, completed: 100, running: 21, failed: 16,
  })
  const source = await readFile(resolve(frontend, 'src/views/requirement-analysis/GeneratedTestCaseList.vue'), 'utf8')
  assert.match(source, /<div v-if="statsLoading"[^>]*role="status"/)
  assert.match(source, /<option value="revising">/)
  assert.match(source, /'revising': this\.\$t\('generatedTestCases\.statusRevising'\)/)
})

test('task aggregate refreshes with the selected status even when task-row loading fails', async t => {
  const calls = []
  const state = await loadGeneratedTaskList(t, async (url, config) => {
    calls.push({ url, config })
    if (url === '/requirement-analysis/testcase-generation/statistics/') {
      return { data: { total: 1, completed: 0, running: 1, failed: 0, revising: 1 } }
    }
    throw new Error('task rows unavailable')
  })
  state.selectedStatus = 'revising'

  await state.loadTasks()
  await flush()

  assert.equal(calls[0].url, '/requirement-analysis/testcase-generation/statistics/')
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0].config.params)), { status: 'revising' })
  assert.deepEqual(JSON.parse(JSON.stringify(state.allStats)), {
    total: 1, completed: 0, running: 1, failed: 0,
  })
})

test('assistant session history loads another page without duplicates', async t => {
  const calls = []
  const h = await loadAssistant(t, {
    get: async (url, config) => {
      calls.push({ url, config })
      const page = config?.params?.page || 1
      return page === 1
        ? { data: { results: [{ id: 2, updated_at: '2026-11-02' }, { id: 1, updated_at: '2026-11-01' }], next: 'page-2' } }
        : { data: { results: [{ id: 1, updated_at: '2026-11-01' }, { id: 3, updated_at: '2026-10-31' }], next: null } }
    },
    post: async () => ({ data: {} }),
    delete: async () => ({ data: {} }),
  })

  await h.state.loadHistory()
  assert.equal(h.state.historyHasMore.value, true)
  await h.state.loadMoreHistory()

  assert.deepEqual(calls.map(call => call.config.params.page), [1, 2])
  assert.deepEqual(h.state.historySessions.value.map(session => session.id), [2, 1, 3])
  assert.equal(h.state.historyHasMore.value, false)
})

test('assistant history distinguishes a failed load from empty history and can retry', async t => {
  let attempts = 0
  const h = await loadAssistant(t, {
    get: async () => {
      attempts += 1
      if (attempts === 1) throw new Error('offline')
      return { data: { results: [], next: null } }
    },
    post: async () => ({ data: {} }),
    delete: async () => ({ data: {} }),
  })

  await h.state.loadHistory()
  assert.equal(h.state.historyError.value, 'assistant.historyLoadFailed')
  assert.equal(h.state.historyEmpty.value, false)
  await h.state.retryHistoryLoad()
  assert.equal(h.state.historyError.value, '')
  assert.equal(h.state.historyEmpty.value, true)

  const source = await readFile(resolve(frontend, 'src/views/assistant/AssistantView.vue'), 'utf8')
  assert.match(source, /historyError/)
  assert.match(source, /historyEmpty/)
  assert.match(source, /retryHistoryLoad/)
})

test('stale assistant history and message failures cannot overwrite a newer selection', async t => {
  const staleHistoryRequest = deferred()
  const messageRequest = deferred()
  let historyCalls = 0
  const h = await loadAssistant(t, {
    get: url => {
      if (url === '/assistant/sessions/') {
        historyCalls += 1
        return historyCalls === 1
          ? staleHistoryRequest.promise
          : Promise.resolve({ data: { results: [{ id: 9, updated_at: '2026-11-03' }], next: null } })
      }
      if (url.includes('/1/messages/')) return messageRequest.promise
      return Promise.resolve({ data: [{ id: 22, role: 'assistant', content: 'current session' }] })
    },
    post: async () => ({ data: {} }),
    delete: async () => ({ data: {} }),
  })

  const staleHistory = h.state.loadHistory()
  const currentHistory = h.state.loadHistory()
  const loadFirstMessages = h.state.switchToSession({ id: 1, session_id: 'first' })
  const loadSecondMessages = h.state.switchToSession({ id: 2, session_id: 'second' })
  await Promise.all([currentHistory, loadSecondMessages])
  messageRequest.reject(new Error('stale message failure'))
  await loadFirstMessages
  staleHistoryRequest.reject(new Error('stale history failure'))
  await staleHistory
  await flush()

  assert.equal(h.state.currentSession.value.id, 2)
  assert.equal(h.state.messagesError.value, '')
  assert.deepEqual(h.state.messages.value.map(message => message.id), [22])
  assert.deepEqual(h.state.historySessions.value.map(session => session.id), [9])
  assert.equal(h.state.historyError.value, '')
})

test('assistant session message history shows a retryable load error separately from empty history', async t => {
  let attempts = 0
  const h = await loadAssistant(t, {
    get: async () => {
      attempts += 1
      if (attempts === 1) throw new Error('offline')
      return { data: [] }
    },
    post: async () => ({ data: {} }),
    delete: async () => ({ data: {} }),
  })
  await h.state.switchToSession({ id: 5, session_id: 'empty' })
  assert.equal(h.state.messagesEmpty.value, false)
  assert.equal(h.state.messagesError.value, 'assistant.messages.loadMessageFailed')
  await h.state.retrySessionMessages()
  assert.equal(h.state.messagesError.value, '')
  assert.equal(h.state.messagesEmpty.value, true)

  const source = await readFile(resolve(frontend, 'src/views/assistant/AssistantView.vue'), 'utf8')
  assert.match(source, /messagesError/)
  assert.match(source, /retrySessionMessages/)
  assert.match(source, /messagesEmpty/)
})
