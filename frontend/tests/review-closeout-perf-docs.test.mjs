import assert from 'node:assert/strict'
import test from 'node:test'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'

async function monitor(t, getExecution, getRealtime = async () => ({ data: {} })) {
  const h = await loadSfcSetup('src/views/performance-testing/ExecutionMonitor.vue', {
    'vue-router': { useRoute: () => ({ params: { id: '12' }, hash: '' }), useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': { ArrowLeft: {}, VideoPause: {}, Document: {}, Refresh: {}, CircleCheck: {}, CircleClose: {} },
    './components/MetricCards.vue': { default: {} }, './components/RealtimeChart.vue': { default: {} },
    './shared': { statusTagType: () => 'danger', slaTagType: () => 'info', formatDuration: () => '', apiError: error => error.message },
    '@/utils/websocket': { buildWebSocketUrl: () => '', issueWebSocketTicket: async () => '' },
    '@/api/performance-testing': {
      getPerfExecution: getExecution, getPerfRealtime: getRealtime,
      stopPerfExecution: async () => ({}), getEngineStatus: async () => ({ data: {} }),
      getPerfRunLog: async () => ({ data: { content: '' } }),
      getPerfRequestStats: async () => ({ data: [] }), getPerfScenario: async () => ({ data: {} }),
    },
  })
  t.after(h.dispose)
  return h
}

test('nonterminal detail refresh cannot erase a terminal SLA failure, error or summary', async t => {
  const h = await monitor(t, async () => ({ data: {
    status: 'RUNNING', sla_result: 'NOT_EVALUATED', error_message: '', summary: { total_requests: 1 }, progress: 5,
  } }))
  Object.assign(h.state.execution, {
    status: 'COMPLETED', sla_result: 'FAILED', error_message: 'SLA threshold exceeded', summary: { total_requests: 30 },
  })
  h.state.progress.value = 100
  await h.state.onFinished('COMPLETED')
  assert.equal(h.state.execution.status, 'COMPLETED')
  assert.equal(h.state.execution.sla_result, 'FAILED')
  assert.equal(h.state.execution.error_message, 'SLA threshold exceeded')
  assert.equal(h.state.execution.summary.total_requests, 30)
  assert.equal(h.state.progress.value, 100)
  assert.equal(h.messages[0].type, 'warning')
  assert.match(h.messages[0].text, /sla[.]FAILED/)
})

test('an in-flight realtime response cannot roll back terminal execution details', async t => {
  const realtime = deferred()
  const h = await monitor(t, async () => ({ data: {
    status: 'COMPLETED', sla_result: 'FAILED', error_message: 'Terminal failure',
  } }), () => realtime.promise)
  h.state.execution.status = 'RUNNING'
  const pending = h.state.pollOnce()
  await h.state.onFinished('COMPLETED')
  realtime.resolve({ data: { status: 'RUNNING', sla_result: 'NOT_EVALUATED', error_message: '' } })
  await pending
  assert.equal(h.state.execution.status, 'COMPLETED')
  assert.equal(h.state.execution.sla_result, 'FAILED')
  assert.equal(h.state.execution.error_message, 'Terminal failure')
})

const docA = { name: 'folder/a.md', title: 'A' }
const docB = { name: 'folder/b.md', title: 'B' }
const docC = { name: 'folder/c.md', title: 'C' }
const click = href => ({
  target: { closest: () => ({ getAttribute: () => href }) },
  preventDefault() { this.prevented = true },
})

async function docsPage(t, get) {
  const scrolls = []
  const headings = ['Setup', 'Setup', '部署 Setup'].map(textContent => ({
    textContent,
    scrollIntoView: () => scrolls.push(textContent),
  }))
  const h = await loadSfcSetup('src/views/docs-center/DocsCenter.vue', {
    '@/utils/api': { default: { get } },
    '@/utils/safe-html': { renderSafeMarkdown: value => value },
    '@element-plus/icons-vue': { Search: {} },
  })
  t.after(h.dispose)
  h.state.docs.value = [docA, docB, docC]
  h.state.currentDoc.value = docA
  if (h.state.contentRef) h.state.contentRef.value = { querySelectorAll: () => headings }
  return { ...h, scrolls }
}

test('cross-document Markdown fragment selects the matching heading, including Unicode and duplicates', async t => {
  const paths = []
  const h = await docsPage(t, async (_url, config) => {
    paths.push(config.params.name)
    return { data: { content: '# Setup\n# Setup\n# 部署 Setup' } }
  })
  await h.state.handleDocLink(click('b.md#setup-1'))
  assert.equal(h.state.currentDoc.value.name, docB.name)
  assert.deepEqual(h.scrolls, ['Setup'])
  await h.state.handleDocLink(click('a.md#%E9%83%A8%E7%BD%B2-setup'))
  assert.deepEqual(h.scrolls, ['Setup', '部署 Setup'])
  assert.deepEqual(paths, [docB.name, docA.name])
})

test('same-document anchor scrolls inside the reader without issuing a document request', async t => {
  const h = await docsPage(t, async () => assert.fail('Same-document anchors do not fetch a document'))
  const event = click('#setup')
  await h.state.handleDocLink(event)
  assert.equal(event.prevented, true)
  assert.deepEqual(h.scrolls, ['Setup'])
})

test('an obsolete cross-document response cannot scroll a newly selected document', async t => {
  const late = deferred()
  const h = await docsPage(t, async (_url, config) => config.params.name === docB.name
    ? late.promise : { data: { content: '# C' } })
  const pending = h.state.handleDocLink(click('b.md#setup'))
  await h.state.loadContent(docC)
  late.resolve({ data: { content: '# Setup' } })
  await pending
  assert.equal(h.state.currentDoc.value.name, docC.name)
  assert.deepEqual(h.scrolls, [])
})
