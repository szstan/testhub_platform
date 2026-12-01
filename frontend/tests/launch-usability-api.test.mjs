import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import dayjs from 'dayjs'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'
import * as pagination from '../src/utils/api-test-case-pagination.mjs'

const instances = []

async function loadView(path, imports = {}, globals = {}) {
  const instance = await loadSfcSetup(path, imports, globals)
  instances.push(instance)
  return instance
}

test.afterEach(() => instances.splice(0).forEach(instance => instance.dispose()))

const interfaceImports = api => ({
  '@/utils/api': { default: api },
  '@/router': { default: { push() {} } },
  '@/utils/safe-html': { escapeHtml: value => value },
  './components/KeyValueEditor.vue': { default: {} },
  '@/components/DataFactorySelector.vue': { default: {} },
  '@/utils/requestModel': { RequestModelParser: class {} },
  '@/api/data-factory': { getVariableFunctions: async () => [] },
  '@/utils/codeGenerator': { CodeGenerator: class {} },
  'lodash-es': { debounce: callback => callback },
  '@element-plus/icons-vue': Object.fromEntries(
    ['Plus', 'Folder', 'Document', 'MagicStick', 'Search', 'Close', 'CopyDocument', 'Delete']
      .map(name => [name, {}])
  ),
})

async function interfaceView(api = {}) {
  return loadView('src/views/api-testing/InterfaceManagement.vue', interfaceImports({
    get: async () => ({ data: [] }),
    post: async () => ({ data: {} }),
    put: async () => ({ data: {} }),
    ...api,
  }), {
    URL,
    document: { removeEventListener() {} },
    console: { error() {}, log() {}, warn() {} },
  })
}

async function historyView(api, confirm) {
  return loadView('src/views/api-testing/RequestHistory.vue', {
    '@/utils/api': { default: api },
    'vue-i18n': { useI18n: () => ({ t: (key, params) => `${key} ${JSON.stringify(params || {})}` }) },
    '@/api/api-testing': {
      deleteRequestHistory: async () => ({}),
      batchDeleteRequestHistory: async () => ({}),
      clearRequestHistory: async () => ({ data: { deleted_count: 0, remaining_count: 0 } }),
    },
    './components/HistoryTable.vue': { default: {} },
    dayjs: { default: dayjs },
  }, { confirm })
}

test('history rerun confirms current saved request and environment instead of replaying redacted evidence', async () => {
  const calls = []
  const confirmations = []
  const h = await historyView({
    get: async () => ({ data: { count: 0, results: [] } }),
    post: async (...args) => { calls.push(args); return { data: {} } },
  }, async (...args) => { confirmations.push(args); return true })
  const history = {
    request: { id: 17, name: 'Login', request_type: 'HTTP' },
    environment: { id: 4, name: 'QA' },
    request_data: { body: { type: 'json', data: { password: '[REDACTED]' } } },
  }

  await h.state.retryRequest(history)

  assert.equal(confirmations.length, 1)
  assert.match(confirmations[0][0], /confirmRerunCurrentDefinition/)
  assert.match(confirmations[0][1], /confirmRerunCurrentDefinitionTitle/)
  assert.match(confirmations[0][0], /Login/)
  assert.match(confirmations[0][0], /QA/)
  assert.deepEqual(plain(calls), [[
    '/api-testing/requests/17/execute/',
    { environment_id: 4 },
  ]])
})

test('history retry cancellation does not execute the saved request', async () => {
  const calls = []
  const h = await historyView({
    get: async () => ({ data: { count: 0, results: [] } }),
    post: async (...args) => { calls.push(args); return { data: {} } },
  }, async () => { throw 'cancel' })

  await h.state.retryRequest({ request: { id: 8, request_type: 'HTTP' }, environment: null })
  assert.deepEqual(calls, [])
})

test('WebSocket workbench message history is labeled session-only and not persisted request history', async () => {
  const interfaceSource = await readFile(new URL('../src/views/api-testing/InterfaceManagement.vue', import.meta.url), 'utf8')
  const historySource = await readFile(new URL('../src/views/api-testing/RequestHistory.vue', import.meta.url), 'utf8')
  assert.match(interfaceSource, /apiTesting\.interface\.webSocketSessionOnly/)
  assert.match(historySource, /apiTesting\.history\.webSocketSessionOnly/)
})

test('scheduled task request selector only offers HTTP requests', async () => {
  const source = await readFile(new URL('../src/views/api-testing/ScheduledTasks.vue', import.meta.url), 'utf8')
  assert.match(source, /v-for="request in httpApiRequests"/)
  const requests = [
    { id: 1, name: 'REST', request_type: 'HTTP' },
    { id: 2, name: 'Socket', request_type: 'WEBSOCKET' },
  ]
  const view = await loadView('src/views/api-testing/ScheduledTasks.vue', {
    '@/utils/api': { default: { get: async path => ({ data: path.includes('/requests/') ? requests : [] }) } },
    '@/utils/api-test-case-pagination.mjs': pagination,
    '@element-plus/icons-vue': { Plus: {}, ArrowDown: {} },
    '@/api/api-testing.js': {
      getScheduledTasks: async () => ({ data: { results: [], count: 0 } }),
      createScheduledTask: async () => ({}), updateScheduledTask: async () => ({}),
      deleteScheduledTask: async () => ({}), runScheduledTask: async () => ({}),
      getExecutionLogs: async () => ({}),
    },
  })
  const result = await view.state.loadResourceOptions()
  assert.equal(result, true)
  assert.deepEqual(view.state.httpApiRequests.value.map(request => request.id), [1])
  assert.equal(view.state.apiRequests.value.length, requests.length)
})

test('invalid JSON mode blocks save and send while explicit Text mode sends malformed content', async () => {
  const calls = []
  const h = await interfaceView({
    put: async (...args) => { calls.push(['put', ...args]); return { data: { id: 9 } } },
    post: async (...args) => { calls.push(['post', ...args]); return { data: { success: true } } },
  })
  h.state.selectedRequest.value = {
    id: 9, name: 'Payload', method: 'POST', request_type: 'HTTP',
    url: 'https://api.example.invalid/items', headers: [], params: [], body: {},
  }
  h.state.bodyType.value = 'raw'
  h.state.rawType.value = 'json'
  h.state.rawBody.value = '{invalid'

  await h.state.saveRequest()
  await h.state.sendRequest()
  assert.deepEqual(calls, [])
  assert.ok(h.messages.some(message => message.type === 'error'))

  h.state.rawType.value = 'text'
  await h.state.sendRequest()
  assert.deepEqual(plain(calls), [[
    'post',
    '/api-testing/requests/9/execute/',
    {
      url: 'https://api.example.invalid/items', method: 'POST', params: {},
      headers: [], environment_id: null,
      body: { type: 'raw', data: '{invalid' },
    },
  ]])
})

test('HTTP method selector excludes unsupported CONNECT and TRACE', async () => {
  const h = await interfaceView()
  assert.deepEqual(plain(h.state.availableMethods), ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'])
})

test('environment project selector loads the full paginated API result', async () => {
  const calls = []
  const projects = Array.from({ length: 205 }, (_, index) => ({ id: index + 1, name: `Project ${index + 1}` }))
  const h = await loadView('src/views/api-testing/EnvironmentManagement.vue', {
    '@/utils/api': { default: { get: async (path, options = {}) => {
      const params = options.params || { page: 1, page_size: 20 }
      calls.push({ path, ...params })
      const start = (params.page - 1) * params.page_size
      const results = projects.slice(start, start + params.page_size)
      return { data: {
        count: projects.length,
        results,
        next: start + params.page_size < projects.length ? `?page=${params.page + 1}` : null,
      } }
    } } },
    '@/utils/api-test-case-pagination.mjs': pagination,
    './components/EnvironmentTable.vue': { default: {} },
    '@element-plus/icons-vue': { Plus: {}, Delete: {} },
  })

  await h.state.loadProjects()

  assert.equal(h.state.projects.value.length, projects.length)
  assert.equal(h.state.projects.value.at(-1).id, 205)
  assert.equal(calls.length, 3)
  assert.deepEqual(calls.map(call => call.page), [1, 2, 3])
})
