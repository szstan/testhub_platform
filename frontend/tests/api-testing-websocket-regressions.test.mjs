import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'
import { buildWebSocketUrl } from '../src/utils/api-testing-websocket.mjs'

async function setupInterface() {
  const sockets = []
  class Socket {
    constructor(url) { this.url = url; sockets.push(this) }
    send() {}
    close() { this.closed = true }
  }
  const view = await loadSfcSetup('src/views/api-testing/InterfaceManagement.vue', {
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    '@/router': { default: { push() {} } },
    '@/utils/safe-html': { escapeHtml: value => value },
    './components/KeyValueEditor.vue': { default: {} },
    '@/components/DataFactorySelector.vue': { default: {} },
    '@/utils/requestModel': { RequestModelParser: class {} },
    '@/api/data-factory': { getVariableFunctions: async () => [] },
    '@/utils/codeGenerator': { CodeGenerator: class {} },
    'lodash-es': { debounce: fn => fn },
    '@element-plus/icons-vue': Object.fromEntries(
      ['Plus', 'Folder', 'Document', 'MagicStick', 'Search', 'Close', 'CopyDocument', 'Delete'].map(name => [name, {}])
    ),
  }, { URL, WebSocket: Socket, Blob, document: { removeEventListener() {} }, console: { error() {}, log() {}, warn() {} } })
  return { ...view, sockets }
}

test('an API WebSocket connect request is ignored while the selected socket is CONNECTING', async () => {
  const view = await setupInterface()
  try {
    view.state.selectedRequest.value = { url: 'ws://localhost/socket', request_type: 'WEBSOCKET', headers: {} }
    await view.state.toggleWebSocketConnection()
    await view.state.toggleWebSocketConnection()

    assert.equal(view.sockets.length, 1)
    assert.equal(view.state.websocketConnectionStatus.value, 'connecting')
    assert.equal(view.state.websocketConnection.value, view.sockets[0])
  } finally { view.dispose() }
})

test('late events from a closed API WebSocket cannot clear or overwrite its replacement', async () => {
  const view = await setupInterface()
  try {
    view.state.selectedRequest.value = { url: 'ws://localhost/socket', request_type: 'WEBSOCKET', headers: {} }
    await view.state.toggleWebSocketConnection()
    const stale = view.sockets[0]
    stale.onopen()

    await view.state.toggleWebSocketConnection()
    await view.state.toggleWebSocketConnection()
    const current = view.sockets[1]
    current.onopen()
    const messageCount = view.state.websocketMessages.value.length

    stale.onerror()
    stale.onclose()
    stale.onmessage({ data: 'stale message' })

    assert.equal(view.state.websocketConnectionStatus.value, 'connected')
    assert.equal(view.state.websocketConnection.value, current)
    assert.equal(view.state.websocketMessages.value.length, messageCount)
    assert.equal(view.messages.some(message => message.text === 'WebSocket连接失败'), false)
  } finally { view.dispose() }
})

test('WebSocket environment placeholders follow HTTP current-to-initial fallback and exact keys', () => {
  assert.equal(
    buildWebSocketUrl('ws://localhost/{{token}}', {}, { token: { currentValue: '', initialValue: 'fallback' } }),
    'ws://localhost/fallback'
  )
  assert.throws(
    () => buildWebSocketUrl('ws://localhost/{{ token }}', {}, { token: { currentValue: 'current', initialValue: 'initial' } }),
    /invalid-websocket-request/
  )
})
