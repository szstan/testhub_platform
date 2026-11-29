import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

async function setup(t) {
  const sockets = []
  class Socket {
    constructor(url) { this.url = url; this.sent = []; sockets.push(this) }
    send(value) { this.sent.push(value) }
    close() { this.closed = true }
  }
  const h = await loadSfcSetup('src/views/api-testing/InterfaceManagement.vue', {
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    '@/router': { default: { push() {} } },
    '@/utils/safe-html': { escapeHtml: value => value },
    './components/KeyValueEditor.vue': { default: {} },
    '@/components/DataFactorySelector.vue': { default: {} },
    '@/utils/requestModel': { RequestModelParser: class {} },
    '@/api/data-factory': { getVariableFunctions: async () => [] },
    '@/utils/codeGenerator': { CodeGenerator: class {} },
    'lodash-es': { debounce: fn => fn },
    '@element-plus/icons-vue': Object.fromEntries(['Plus', 'Folder', 'Document', 'MagicStick', 'Search', 'Close', 'CopyDocument', 'Delete'].map(name => [name, {}])),
  }, { URL, WebSocket: Socket, Blob, document: { removeEventListener() {} }, console: { error() {}, log() {}, warn() {} } })
  t.after(h.dispose)
  return { ...h, sockets }
}

test('switching API request cannot send the new request message over the previous request socket', async t => {
  const h = await setup(t)
  h.state.selectedRequest.value = { id: 1, url: 'ws://localhost/first', request_type: 'WEBSOCKET', headers: {} }
  await h.state.toggleWebSocketConnection()
  const previous = h.sockets[0]
  previous.onopen()
  h.state.selectSearchResult({ id: 2, url: 'ws://localhost/second', request_type: 'WEBSOCKET', headers: {} })
  h.state.websocketMessageContent.value = 'second-request-only'
  h.state.sendWebSocketMessage()
  assert.deepEqual(previous.sent, [])
  assert.equal(previous.closed, true)
  assert.equal(h.state.websocketConnectionStatus.value, 'disconnected')
  assert.equal(h.state.websocketMessages.value.length, 0)
})

test('query parameter edits disconnect the prior target before another message can be sent', async t => {
  const h = await setup(t)
  h.state.selectedRequest.value = {
    id: 1, url: 'ws://localhost/socket', request_type: 'WEBSOCKET', headers: {},
    params: [{ key: 'channel', value: 'first', enabled: true }],
  }
  await h.state.toggleWebSocketConnection()
  const previous = h.sockets[0]
  previous.onopen()
  assert.equal(new URL(previous.url).searchParams.get('channel'), 'first')
  h.state.selectedRequest.value.params[0].value = 'second'
  h.state.websocketMessageContent.value = 'second-channel-only'
  h.state.sendWebSocketMessage()
  assert.equal(previous.closed, true)
  assert.deepEqual(previous.sent, [])
  assert.equal(h.state.websocketMessages.value.length, 0)
  assert.equal(h.state.websocketConnectionStatus.value, 'disconnected')
  await h.state.toggleWebSocketConnection()
  assert.equal(new URL(h.sockets[1].url).searchParams.get('channel'), 'second')
})

test('query parameter enablement while CONNECTING invalidates the prior connection', async t => {
  const h = await setup(t)
  h.state.selectedRequest.value = {
    id: 1, url: 'ws://localhost/socket', request_type: 'WEBSOCKET', headers: {},
    params: [{ key: 'channel', value: 'first', enabled: true }],
  }
  await h.state.toggleWebSocketConnection()
  h.state.selectedRequest.value.params[0].enabled = false
  assert.equal(h.sockets[0].closed, true)
  assert.equal(h.state.websocketConnection.value, null)
})

test('header or selected environment variable edits invalidate an already connected target', async t => {
  const h = await setup(t)
  h.state.environments.value = [{ id: 1, variables: { channel: 'first' } }]
  h.state.selectedEnvironment.value = 1
  h.state.selectedRequest.value = {
    id: 1, url: 'ws://localhost/socket', request_type: 'WEBSOCKET', headers: {},
    params: { channel: '{{channel}}' },
  }
  await h.state.toggleWebSocketConnection()
  h.sockets[0].onopen()
  h.state.environments.value[0].variables.channel = 'second'
  assert.equal(h.sockets[0].closed, true)
  await h.state.toggleWebSocketConnection()
  const current = h.sockets[1]
  current.onopen()
  assert.equal(new URL(current.url).searchParams.get('channel'), 'second')
  h.state.selectedRequest.value.headers.Authorization = 'new-handshake-value'
  assert.equal(current.closed, true)
  assert.equal(h.state.websocketConnection.value, null)
})

test('changing environment or URL while connecting closes the socket for the previous target', async t => {
  const h = await setup(t)
  h.state.selectedRequest.value = { id: 1, url: 'ws://localhost/first', request_type: 'WEBSOCKET', headers: {} }
  await h.state.toggleWebSocketConnection()
  h.state.selectedEnvironment.value = 2
  assert.equal(h.sockets[0].closed, true)
  assert.equal(h.state.websocketConnection.value, null)
  await h.state.toggleWebSocketConnection()
  h.state.selectedRequest.value.url = 'ws://localhost/second'
  assert.equal(h.sockets[1].closed, true)
  assert.equal(h.state.websocketConnectionStatus.value, 'disconnected')
})
