import assert from 'node:assert/strict'
import test from 'node:test'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'
import { getBlobApiErrorMessage } from '../src/utils/blob-error-message.mjs'

const icons = Object.fromEntries([
  'Plus', 'Delete', 'ChatDotRound', 'User', 'Cpu', 'Promotion', 'Loading', 'UserFilled', 'ArrowDown',
  'InfoFilled', 'UploadFilled', 'FolderAdd', 'Check'
].map(name => [name, {}]))
const flush = () => new Promise(resolve => setImmediate(resolve))

async function assistant(t, api) {
  const h = await loadSfcSetup('src/views/assistant/AssistantView.vue', {
    '@/utils/api': { default: api },
    '@/utils/safe-html': { renderSafeMarkdown: value => value },
    '@/stores/user': { useUserStore: () => ({ user: null, logout() {} }) },
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': icons,
  }, { console: { ...console, error() {} } })
  t.after(h.dispose)
  return h
}

test('assistant send accepts a browser click event and sends the current input text', async t => {
  const calls = []
  const h = await assistant(t, {
    get: async () => ({ data: [] }),
    post: async (url, data) => {
      calls.push({ url, data })
      return { data: {
        user_message: { id: 11, role: 'user', content: data.message, delivery_status: 'sent' },
        assistant_message: { id: 12, role: 'assistant', content: 'accepted' },
      } }
    },
    delete: async () => ({ data: {} }),
  })
  h.state.currentSession.value = { id: 1, session_id: 'click-session' }
  h.state.inputMessage.value = 'a prompt sent by clicking'
  await h.state.sendMessage(new Event('click'))
  assert.equal(calls.length, 1)
  assert.equal(calls[0].data.message, 'a prompt sent by clicking')
  assert.equal(h.state.inputMessage.value, '')
  assert.equal(h.state.messages.value[0].content, 'a prompt sent by clicking')
})

test('late history loads cannot replace a newer assistant session selection', async t => {
  const first = deferred()
  const second = deferred()
  const h = await assistant(t, {
    get: url => url.includes('/1/') ? first.promise : second.promise,
    post: async () => ({ data: {} }),
    delete: async () => ({ data: {} }),
  })

  const loadFirst = h.state.switchToSession({ id: 1, session_id: 'first' })
  const loadSecond = h.state.switchToSession({ id: 2, session_id: 'second' })
  second.resolve({ data: [{ id: 20, role: 'assistant', content: 'second session' }] })
  await loadSecond
  first.resolve({ data: [{ id: 10, role: 'assistant', content: 'first session' }] })
  await loadFirst

  assert.equal(h.state.currentSession.value.id, 2)
  assert.deepEqual(h.state.messages.value.map(message => message.id), [20])
})

test('a late send response never pops or appends into the newly selected assistant session', async t => {
  const sent = deferred()
  const h = await assistant(t, {
    get: async () => ({ data: [{ id: 22, role: 'assistant', content: 'new session content' }] }),
    post: url => url === '/assistant/chat/send_message/' ? sent.promise : Promise.resolve({
      data: { id: 1, session_id: 'first', title: 'First' }
    }),
    delete: async () => ({ data: {} }),
  })
  h.state.currentSession.value = { id: 1, session_id: 'first', title: 'First' }
  h.state.inputMessage.value = 'prompt for first session'
  const sending = h.state.sendMessage()

  await h.state.switchToSession({ id: 2, session_id: 'second', title: 'Second' })
  sent.resolve({ data: {
    user_message: { id: 11, role: 'user', content: 'prompt for first session' },
    assistant_message: { id: 12, role: 'assistant', content: 'late reply' },
    conversation_id: 'conversation-first',
  } })
  await sending

  assert.equal(h.state.currentSession.value.id, 2)
  assert.deepEqual(h.state.messages.value, [
    { id: 22, role: 'assistant', content: 'new session content' },
  ])
})

test('failed assistant message remains retryable in the same session', async t => {
  const calls = []
  const h = await assistant(t, {
    get: async () => ({ data: [] }),
    post: async (url, data) => {
      calls.push({ url, data })
      if (calls.length === 1) {
        throw Object.assign(new Error('timeout'), { response: { data: {
          error: 'API请求超时',
          user_message: {
            id: 8, role: 'user', content: data.message,
            delivery_status: 'failed', delivery_error: 'API请求超时',
          },
        } } })
      }
      return { data: {
        user_message: { id: 9, role: 'user', content: data.message, delivery_status: 'sent' },
        assistant_message: { id: 10, role: 'assistant', content: 'recovered' },
      } }
    },
    delete: async () => ({ data: {} }),
  })
  h.state.currentSession.value = { id: 3, session_id: 'retry-session', title: 'Retry session' }
  h.state.inputMessage.value = 'retry this prompt'

  await h.state.sendMessage()
  assert.equal(h.state.messages.value[0].delivery_status, 'failed')
  assert.equal(h.state.messages.value[0].delivery_error, 'API请求超时')
  await h.state.retryMessage(h.state.messages.value[0])

  assert.deepEqual(JSON.parse(JSON.stringify(calls.map(call => call.data))), [
    { session_id: 'retry-session', message: 'retry this prompt' },
    { session_id: 'retry-session', message: 'retry this prompt' },
  ])
  assert.equal(h.state.messages.value[0].delivery_status, 'failed')
  assert.deepEqual(JSON.parse(JSON.stringify(h.state.messages.value.slice(1).map(message => message.id))), [9, 10])
})

test('batch polling marks stale progress and retries with the same batch automatically', async t => {
  let reads = 0
  const h = await loadSfcSetup('src/views/llm-judge/BatchJudge.vue', {
    '@/api/llm-judge': {
      createBatchJudge: async () => ({ data: {} }),
      getBatchProgress: async id => {
        reads += 1
        if (reads === 1) throw new Error('temporary outage')
        return { data: { id, status: 'running', progress: 40, scored: 2, total: 5 } }
      },
      getBatchRecords: async () => ({ data: [] }),
      getBatchList: async () => ({ data: [] }),
      getRubricList: async () => ({ data: [] }),
      uploadBatchFile: async () => ({ data: {} }),
      downloadBatchTemplate: async () => {},
      pauseBatch: async () => ({ data: {} }),
      resumeBatch: async () => ({ data: {} }),
      cancelBatch: async () => ({ data: {} }),
      exportBatchResults: async () => {},
    },
    '@/utils/blob-error-message.mjs': { getBlobApiErrorMessage },
    '@element-plus/icons-vue': icons,
  })
  t.after(h.dispose)
  h.state.currentBatch.value = { id: 7, status: 'running', progress: 20 }

  h.state.startPolling(7)
  await flush()
  assert.equal(h.state.progressStale.value, true)
  assert.equal(reads, 1)
  assert.equal(h.timers.length, 1)

  await h.timers[0]()
  assert.equal(h.state.progressStale.value, false)
  assert.equal(h.state.currentBatch.value.progress, 40)
  assert.equal(reads, 2)
})

test('history export sends all active filters without page pagination', async t => {
  const calls = []
  const h = await loadSfcSetup('src/views/llm-judge/HistoryList.vue', {
    '@/api/llm-judge': {
      getRecordList: async () => ({ data: { results: [], count: 0 } }),
      exportJudgeRecords: async params => calls.push(params),
    },
    '@/utils/blob-error-message.mjs': { getBlobApiErrorMessage },
  })
  t.after(h.dispose)
  h.state.filters.search = 'merchant'
  h.state.filters.overall_label = 'excellent'
  h.state.filters.gate_zone = 'green'
  h.state.filters.vetoed_only = true

  await h.state.exportData()
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [{
    search: 'merchant', overall_label: 'excellent', gate_zone: 'green', vetoed: true,
  }])
})
