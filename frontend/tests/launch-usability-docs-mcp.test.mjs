import assert from 'node:assert/strict'
import test from 'node:test'
import { readFile, readdir } from 'node:fs/promises'
import { dirname, resolve, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import dayjs from 'dayjs'
import { loadSfcSetup, deferred } from './helpers/sfc-setup.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const docA = { name: 'folder/a.md', title: 'A' }
const docB = { name: 'folder/b.md', title: 'B' }
async function docsPage(t, get) {
  const h = await loadSfcSetup('src/views/docs-center/DocsCenter.vue', {
    '@/utils/api': { default: { get } },
    '@/utils/safe-html': { renderSafeMarkdown: value => value },
    '@element-plus/icons-vue': { Search: {} },
  })
  h.state.docs.value = [docA, docB]
  t.after(h.dispose)
  return h
}

test('a late document response cannot replace the current selection content or loading state', async t => {
  const a = deferred(), b = deferred()
  const h = await docsPage(t, (_url, options) => options.params.name === docA.name ? a.promise : b.promise)
  const first = h.state.loadContent(docA)
  const second = h.state.loadContent(docB)
  b.resolve({ data: { content: '# B' } })
  await second
  a.resolve({ data: { content: '# A' } })
  await first
  assert.equal(h.state.currentDoc.value.name, docB.name)
  assert.equal(h.state.currentContent.value, '# B')
  assert.equal(h.state.contentLoading.value, false)
})

test('failed document selection clears the prior article, exposes error and can be retried', async t => {
  let fail = false
  const h = await docsPage(t, async () => {
    if (fail) throw new Error('offline document fixture')
    return { data: { content: '# Loaded' } }
  })
  await h.state.loadContent(docA)
  fail = true
  await h.state.loadContent(docB)
  assert.equal(h.state.currentContent.value, '')
  assert.equal(h.state.contentError.value, true)
  fail = false
  await h.state.loadContent(h.state.currentDoc.value)
  assert.equal(h.state.contentError.value, false)
  assert.equal(h.state.currentContent.value, '# Loaded')
})

test('a document response after leaving the view cannot populate disposed content', async t => {
  const late = deferred()
  const h = await docsPage(t, () => late.promise)
  const loading = h.state.loadContent(docA)
  h.dispose()
  late.resolve({ data: { content: '# Too late' } })
  await loading
  assert.equal(h.state.currentContent.value, '')
})

test('internal markdown links use only the known document list and preserve the reader route', async t => {
  const requested = []
  const h = await docsPage(t, async (_url, options) => {
    requested.push(options.params.name)
    return { data: { content: '# Target' } }
  })
  h.state.currentDoc.value = docA
  let prevented = 0
  const click = href => ({
    target: { closest: () => ({ getAttribute: () => href }) },
    preventDefault: () => { prevented++ },
  })
  await h.state.handleDocLink(click('b.md#usage'))
  assert.deepEqual(requested, [docB.name])
  assert.equal(h.state.currentDoc.value.name, docB.name)
  await h.state.handleDocLink(click('../../private.md'))
  await h.state.handleDocLink(click('missing.md'))
  assert.deepEqual(requested, [docB.name], 'unknown links must not create API paths or filesystem reads')
  assert.equal(prevented, 3)
  assert.ok(h.state.linkError.value)
  await h.state.handleDocLink(click('https://example.invalid/guide.md'))
  assert.equal(prevented, 3, 'safe external links keep ordinary browser behavior')
})

test('served markdown resource links point to another whitelisted document', async () => {
  const directory = resolve(root, 'docs/docs-center')
  const names = (await readdir(directory)).filter(name => name.endsWith('.md'))
  const invalid = []
  for (const name of names) {
    const content = await readFile(resolve(directory, name), 'utf8')
    for (const match of content.matchAll(/\]\(([^)]+\.md(?:#[^)]*)?)\)/g)) {
      const target = match[1].split('#')[0]
      if (/^[a-z][a-z\d+.-]*:/i.test(target)) continue
      const actual = relative(directory, resolve(directory, dirname(name), decodeURIComponent(target))).replaceAll('\\', '/')
      if (!names.includes(actual)) invalid.push(`${name} -> ${target}`)
    }
  }
  assert.deepEqual(invalid, [])
})

async function mcpPage(t, overrides) {
  const api = {
    getMcpTools: async () => ({ data: { tools: [], summary: {} } }),
    getMcpToolDetail: async () => ({ data: {} }),
    getMcpConfig: async () => ({ data: {} }),
    getCallLogs: async () => ({ data: { results: [], count: 0 } }),
    getPendingList: async () => ({ data: { results: [], count: 0 } }),
    approvePending: async () => ({ data: {} }), rejectPending: async () => ({ data: {} }),
    ...overrides,
  }
  const h = await loadSfcSetup('src/views/mcp/McpConsole.vue', {
    '@/api/mcp': api,
    '@element-plus/icons-vue': { Refresh: {}, Connection: {}, CopyDocument: {} },
    dayjs: { default: dayjs },
  }, { setInterval: () => 1, clearInterval() {} })
  t.after(h.dispose)
  return h
}
const disabled = () => Object.assign(new Error('Service unavailable'), { response: { status: 503, data: { detail: 'MCP is disabled. Ask the administrator to enable MCP_ENABLED.' } } })

test('MCP disabled catalog preserves actionable server detail and offers a clean retry', async t => {
  let unavailable = true
  const h = await mcpPage(t, { getMcpTools: async () => {
    if (unavailable) throw disabled()
    return { data: { tools: [{ name: 'fixture.read' }], summary: { total: 1 } } }
  } })
  await h.state.loadTools()
  assert.ok(h.messages.some(message => message.type === 'error' && message.text.includes('MCP_ENABLED')))
  assert.ok(h.state.toolsError.value.includes('MCP_ENABLED'))
  unavailable = false
  await h.state.loadTools()
  assert.equal(h.state.toolsError.value, '')
  assert.equal(h.state.toolList.value[0].name, 'fixture.read')
})

test('MCP configuration errors include server preconditions without fabricating a config', async t => {
  const h = await mcpPage(t, { getMcpConfig: async () => { throw disabled() } })
  await h.state.openConfig()
  assert.ok(h.messages.some(message => message.text.includes('MCP_ENABLED')))
  assert.equal(h.state.mcpConfig.value, null)
})
