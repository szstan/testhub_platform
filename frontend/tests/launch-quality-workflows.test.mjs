import assert from 'node:assert/strict'
import { test } from 'node:test'
import { nextTick } from 'vue'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'

const icons = Object.fromEntries(('DataLine Menu Grid Clock Operation ArrowRight Document List Lock User MagicStick VideoPlay ChatDotSquare Picture Connection Phone Message Location Ticket OfficeBuilding CreditCard CircleCheck DocumentCopy Search Delete Edit Unlock DataLineIcon Sort Share View Upload').split(' ').map(name => [name, {}]))

async function dataFactory(get = async () => ({ data: {} })) {
  const blobs = []
  const revoked = []
  const downloads = []
  const requests = []
  const view = await loadSfcSetup('src/views/data-factory/DataFactory.vue', {
    'vue-router': { useRouter: () => ({ push() {} }) },
    'element-plus': { ElMessage: { error() {}, warning() {}, success() {} }, ElMessageBox: {}, ElEmpty: {} },
    '@element-plus/icons-vue': icons,
    '@/utils/api': { default: {
      get: async (...args) => { requests.push(args); return get(...args) },
      post: async () => ({ data: {} }), delete: async () => ({ data: {} }),
    } },
    'lodash-es': { debounce: fn => Object.assign(fn, { cancel() {} }) },
  }, {
    Blob,
    URL: { createObjectURL: blob => { blobs.push(blob); return `blob:test-${blobs.length}` }, revokeObjectURL: url => revoked.push(url) },
    document: {
      createElement: () => ({ click() { downloads.push({ href: this.href, download: this.download }) } }),
      body: { appendChild() {}, removeChild() {} },
    },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  })
  return { ...view, blobs, revoked, downloads, requests }
}

const flushWatch = async () => { await nextTick(); await Promise.resolve(); await nextTick() }

test('generated images are fetched through authenticated API transport and use revocable blob URLs', async () => {
  const image = new Blob(['png'], { type: 'image/png' })
  const view = await dataFactory(async () => ({ data: image }))
  try {
    view.state.toolDialogVisible.value = true
    view.state.currentTool.value = { name: 'generate_qrcode' }
    view.state.toolResult.value = { url: '/static_files/img/owned-image.png' }
    await flushWatch()
    assert.equal(view.requests[0][0], '/data-factory/download_static_file/')
    assert.equal(view.requests[0][1].responseType, 'blob')
    assert.equal(view.requests[0][1].params.filename, 'owned-image.png')
    assert.equal(view.state.generatedImageUrl.value, 'blob:test-1')
    view.state.downloadImage(view.state.toolResult.value)
    assert.equal(view.downloads[0].href, 'blob:test-1')
    view.state.toolDialogVisible.value = false
    await flushWatch()
    assert.deepEqual(view.revoked, ['blob:test-1'])
  } finally { view.dispose() }
})

test('late image response cannot overwrite the next tool result or create a leaked URL', async () => {
  const old = deferred()
  const view = await dataFactory((_path, config) => config.params.filename === 'old.png' ? old.promise : Promise.resolve({ data: new Blob(['new']) }))
  try {
    view.state.toolDialogVisible.value = true
    view.state.toolResult.value = { url: '/img/old.png' }
    await flushWatch()
    view.state.toolResult.value = { url: '/img/new.png' }
    await flushWatch()
    old.resolve({ data: new Blob(['old']) })
    await flushWatch()
    assert.equal(view.blobs.length, 1)
    assert.equal(await view.blobs[0].text(), 'new')
  } finally { view.dispose() }
  assert.deepEqual(view.revoked, ['blob:test-1'])
})

test('CSV-to-JSON sends the entered CSV and downloads JSON without a CSV BOM', async () => {
  const view = await dataFactory()
  try {
    view.state.openTool({ name: 'csv_to_json' }, 'json')
    await nextTick()
    view.state.toolForm.value.csv_str = 'name\nAlice'
    assert.equal(view.state.buildInputData().csv_str, 'name\nAlice')
    assert.equal(view.state.buildInputData().separator, ',')
    view.state.toolResult.value = { result: '[{"name":"Alice"}]' }
    view.state.downloadResult()
    assert.match(view.downloads[0].download, /\.json$/)
    assert.match(view.blobs[0].type, /^application\/json/)
    assert.equal(await view.blobs[0].text(), '[{"name":"Alice"}]')
  } finally { view.dispose() }
})

test('saved history opens its input/output and loads input without executing the tool', async () => {
  const view = await dataFactory()
  try {
    view.state.categories.value = [{ category: 'json', tools: [{ name: 'csv_to_json' }] }]
    const record = { id: 7, tool_name: 'csv_to_json', tool_category: 'json', input_data: { csv_str: 'n\nA', separator: ',', has_header: true }, output_data: { result: '[{"n":"A"}]' }, tags: ['saved'] }
    view.state.openHistoryRecord(record)
    assert.equal(view.state.historyDetailVisible.value, true)
    assert.equal(view.state.selectedHistory.value.output_data.result, record.output_data.result)
    await view.state.reuseHistoryInput()
    assert.equal(view.state.toolDialogVisible.value, true)
    assert.equal(view.state.toolForm.value.csv_str, record.input_data.csv_str)
    assert.equal(view.state.toolForm.value.isSaved, false)
    assert.equal(view.state.toolResult.value.result, record.output_data.result)
    assert.equal(view.requests.length, 0)
    view.state.downloadHistoryRecord()
    assert.equal(JSON.parse(await view.blobs[0].text()).input_data.csv_str, record.input_data.csv_str)
  } finally { view.dispose() }
})

async function qualityDetail() {
  const calls = []
  const rows = Array.from({ length: 205 }, (_, index) => ({ id: index + 1 }))
  const list = (kind, params) => {
    calls.push({ kind, ...params })
    const start = (params.page - 1) * params.page_size
    return Promise.resolve({ data: { count: rows.length, results: rows.slice(start, start + params.page_size) } })
  }
  const view = await loadSfcSetup('src/views/quality-intelligence/QualityRunDetail.vue', {
    'vue-router': { useRoute: () => ({ params: { id: '9' } }), useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': { ArrowLeft: {}, Refresh: {}, RefreshRight: {} },
    '@/api/quality-intelligence': {
      getQualityRun: async () => ({ data: { id: 9 } }),
      getQualityRunItems: (_id, params) => list('items', params),
      getQualityRunEvidence: (_id, params) => list('evidence', params),
      getQualityComparisons: params => list('comparisons', params),
      getQualityFailures: params => list('failures', params),
      recomputeQualityRun: async () => ({ data: {} }),
    },
  })
  return { ...view, calls }
}

test('all four quality child collections expose totals and their second page beyond 200 rows', async () => {
  const view = await qualityDetail()
  try {
    await view.mount()
    for (const kind of ['items', 'evidence', 'comparisons', 'failures']) {
      assert.equal(view.state.childTotals[kind], 205)
      assert.equal(view.state[kind].value.length, 200)
      view.state.childPages[kind] = 2
      await view.state.loadChild(kind)
      assert.equal(view.state[kind].value.length, 5)
      assert.equal(view.state[kind].value[0].id, 201)
    }
    assert.equal(view.calls.filter(call => call.page === 2).length, 4)
  } finally { view.dispose() }
})

for (const [isStaff, expectedCalls] of [[false, 0], [true, 1]]) {
  test(`unsaved monitor debug respects current staff permission (${isStaff})`, async () => {
    let calls = 0
    const view = await loadSfcSetup('src/views/monitor/MonitorTargetConfigForm.vue', {
      '@element-plus/icons-vue': { Plus: {}, Remove: {}, Refresh: {}, Monitor: {}, Close: {} },
      '@/stores/user': { useUserStore: () => ({ user: { is_staff: isStaff } }) },
      '@/api/monitor': { debugTest: async () => { calls++; return { data: { ok: true } } } },
    }, {}, { modelValue: {}, type: 'HTTP' })
    try {
      assert.equal(view.state.canDebugUnsaved.value, isStaff)
      await view.state.runDebugTest()
      assert.equal(calls, expectedCalls)
    } finally { view.dispose() }
  })
}
