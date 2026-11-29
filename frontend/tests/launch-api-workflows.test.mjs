import assert from 'node:assert/strict'
import { test } from 'node:test'
import { nextTick } from 'vue'
import dayjs from 'dayjs'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'
import * as pages from '../src/utils/api-test-case-pagination.mjs'
import { buildWebSocketUrl, prepareWebSocketMessage } from '../src/utils/api-testing-websocket.mjs'

async function interfaceView() {
  const sockets = []
  class Socket {
    constructor(url) { this.url = url; this.sent = []; sockets.push(this) }
    send(value) { this.sent.push(value) }
    close() {}
  }
  const view = await loadSfcSetup('src/views/api-testing/InterfaceManagement.vue', {
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    '@/router': { default: { push() {} } },
    '@/utils/safe-html': { escapeHtml: value => value },
    './components/KeyValueEditor.vue': { default: {} },
    '@/components/DataFactorySelector.vue': { default: {} },
    '@/utils/requestModel': { RequestModelParser: class {
      static async parseCurl() { return { method: 'GET', baseURL: 'http://127.0.0.1', path: '/plain', headers: {}, query: {}, body: { mode: 'none' } } }
    } },
    '@/api/data-factory': { getVariableFunctions: async () => [] },
    '@/utils/codeGenerator': { CodeGenerator: class {} },
    'lodash-es': { debounce: fn => fn },
    '@element-plus/icons-vue': Object.fromEntries(['Plus', 'Folder', 'Document', 'MagicStick', 'Search', 'Close', 'CopyDocument', 'Delete'].map(name => [name, {}])),
  }, { URL, WebSocket: Socket, Blob, document: { removeEventListener() {} }, console: { error() {}, log() {}, warn() {} } })
  return { ...view, sockets }
}

test('WebSocket connect uses selected environment values and enabled query options', async () => {
  const view = await interfaceView()
  try {
    view.state.environments.value = [{ id: 8, variables: { host: '127.0.0.1:55111', room: { currentValue: 'room A' } } }]
    view.state.selectedEnvironment.value = 8
    view.state.selectedRequest.value = { url: 'http://{{host}}/socket', request_type: 'WEBSOCKET', headers: {}, params: [{ key: 'room', value: '{{room}}', enabled: true }, { key: 'ignored', value: 'x', enabled: false }] }
    await view.state.toggleWebSocketConnection()
    assert.equal(view.sockets.length, 1)
    assert.equal(view.sockets[0].url, 'ws://127.0.0.1:55111/socket?room=room+A')
    view.sockets[0].onopen()
    view.state.websocketMessageType.value = 'json'
    view.state.websocketMessageContent.value = '{"answer": 42}'
    view.state.sendWebSocketMessage()
    assert.equal(view.sockets[0].sent[0], '{"answer":42}')
    view.state.websocketMessageContent.value = '{invalid'
    view.state.sendWebSocketMessage()
    assert.equal(view.sockets[0].sent.length, 1)
    const file = new Blob(['raw-bytes'], { type: 'application/octet-stream' })
    view.state.websocketMessageType.value = 'binary'
    view.state.websocketBinaryFile.value = file
    view.state.sendWebSocketMessage()
    assert.equal(view.sockets[0].sent[1], file)
    assert.equal(await view.sockets[0].sent[1].text(), 'raw-bytes')
  } finally { view.dispose() }
})

test('unsupported WebSocket headers and unresolved environment values fail before connection', async () => {
  const view = await interfaceView()
  try {
    view.state.selectedRequest.value = { url: 'ws://127.0.0.1/owned', headers: { Authorization: 'Fixture-only' } }
    await view.state.toggleWebSocketConnection()
    assert.equal(view.sockets.length, 0)
    view.state.selectedRequest.value = { url: 'ws://{{missing}}/owned', headers: {} }
    await view.state.toggleWebSocketConnection()
    assert.equal(view.sockets.length, 0)
    assert.throws(() => buildWebSocketUrl('javascript:bad', {}, {}), /invalid-websocket-request/)
    assert.throws(() => prepareWebSocketMessage('binary', '', 'not-a-file'), /missing-websocket-file/)
  } finally { view.dispose() }
})

test('importing bodyless curl clears previous body buffers and serialized request data', async () => {
  const view = await interfaceView()
  try {
    view.state.selectedRequest.value = { id: 3, body: { type: 'json', data: { stale: true } }, headers: {}, params: {} }
    view.state.rawBody.value = '{"stale":true}'
    view.state.curlCommand.value = 'curl http://127.0.0.1/plain'
    await view.state.parseAndImportCurl()
    await nextTick()
    assert.equal(view.state.bodyType.value, 'none')
    assert.equal(view.state.rawBody.value, '')
    assert.equal(view.state.selectedRequest.value.body.type, 'none')
    assert.equal(view.state.selectedRequest.value.body.data, null)
  } finally { view.dispose() }
})

async function scheduledView(get) {
  let creates = 0
  const view = await loadSfcSetup('src/views/api-testing/ScheduledTasks.vue', {
    '@/utils/api': { default: { get } },
    '@/utils/api-test-case-pagination.mjs': pages,
    '@element-plus/icons-vue': { Plus: {}, ArrowDown: {} },
    '@/api/api-testing.js': {
      getScheduledTasks: async () => ({ data: { results: [], count: 0 } }),
      createScheduledTask: async () => { creates++; return {} },
      updateScheduledTask: async () => ({}), deleteScheduledTask: async () => ({}),
      runScheduledTask: async () => ({}), getExecutionLogs: async () => ({}),
    },
  })
  return { ...view, creates: () => creates }
}

test('scheduled resource choices follow every page of all four resource collections', async () => {
  const calls = []
  const rows = Array.from({ length: 205 }, (_, index) => ({ id: index + 1, name: `Resource ${index + 1}`, username: `user${index + 1}` }))
  const view = await scheduledView(async (path, { params }) => {
    calls.push({ path, ...params })
    const start = (params.page - 1) * params.page_size
    return { data: { count: rows.length, results: rows.slice(start, start + params.page_size), next: start + params.page_size < rows.length ? '?page=next' : null } }
  })
  try {
    assert.equal(await view.state.loadResourceOptions(), true)
    for (const key of ['testSuites', 'apiRequests', 'environments', 'users']) assert.equal(view.state[key].value.length, 205)
    assert.equal(new Set(calls.filter(call => call.page > 1).map(call => call.path)).size, 4)
    assert.equal(view.state.resourceOptionsReady.value, true)
  } finally { view.dispose() }
})

test('a later schedule-option page failure is visible, blocks submission, and can be retried', async () => {
  let failing = true
  const view = await scheduledView(async path => {
    if (failing && path.includes('/requests/')) throw new Error('fixture failure')
    return { data: [] }
  })
  try {
    assert.equal(await view.state.loadResourceOptions(), false)
    assert.equal(view.state.resourceOptionsReady.value, false)
    assert.ok(view.state.resourceOptionsError.value)
    await view.state.submitTaskForm()
    assert.equal(view.creates(), 0)
    failing = false
    assert.equal(await view.state.loadResourceOptions(), true)
    assert.equal(view.state.resourceOptionsError.value, '')
  } finally { view.dispose() }
})

async function historyView(confirm) {
  const cleared = []
  const view = await loadSfcSetup('src/views/api-testing/RequestHistory.vue', {
    '@/utils/api': { default: { get: async () => ({ data: { count: 0, results: [] } }) } },
    '@/api/api-testing': {
      deleteRequestHistory: async () => ({}), batchDeleteRequestHistory: async () => ({}),
      clearRequestHistory: async type => { cleared.push(type); return { data: { deleted_count: 5, remaining_count: 0 } } },
    },
    './components/HistoryTable.vue': { default: {} },
    dayjs: { default: dayjs },
  }, { confirm })
  return { ...view, cleared }
}

test('clear-history confirms a frozen protocol and prevents duplicate submissions', async () => {
  const confirm = deferred()
  const view = await historyView(() => confirm.promise)
  try {
    const clearing = view.state.clearHistory()
    await view.state.clearHistory()
    view.state.activeTab.value = 'WEBSOCKET'
    confirm.resolve()
    await clearing
    assert.deepEqual(view.cleared, ['HTTP'])
    assert.equal(view.state.currentPage.value, 1)
    assert.equal(view.state.clearing.value, false)
  } finally { view.dispose() }
})

test('leaving the history page before confirmation cannot issue a later delete request', async () => {
  const confirm = deferred()
  const view = await historyView(() => confirm.promise)
  const clearing = view.state.clearHistory()
  view.dispose()
  confirm.resolve()
  await clearing
  assert.deepEqual(view.cleared, [])
})
