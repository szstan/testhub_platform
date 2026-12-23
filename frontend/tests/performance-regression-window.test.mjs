import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { compileTemplate, parse } from '@vue/compiler-sfc'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

const reportPath = 'src/views/performance-testing/ExecutionReport.vue'

async function setupReport(regressionData) {
  const regressionRequests = []
  const copied = []
  const view = await loadSfcSetup(reportPath, {
    'vue-router': {
      useRoute: () => ({ params: { id: '33' } }),
      useRouter: () => ({ push() {} }),
    },
    '@element-plus/icons-vue': {
      ArrowLeft: {}, Refresh: {}, Link: {}, Download: {}, Share: {}, DocumentCopy: {},
      CircleCheck: {}, CircleClose: {}, MagicStick: {}, Loading: {},
    },
    'echarts/core': { use() {}, init: () => ({ setOption() {}, dispose() {} }) },
    'echarts/charts': { LineChart: {} },
    'echarts/components': { GridComponent: {}, LegendComponent: {}, TooltipComponent: {} },
    'echarts/renderers': { CanvasRenderer: {} },
    '@/utils/safe-html': { renderSafeMarkdown: value => value },
    './components/MetricCards.vue': { default: {} },
    './shared': {
      statusTagType: () => 'success', slaTagType: () => 'success',
      formatTime: value => value || '-', formatDuration: value => String(value),
      apiError: error => error.message,
    },
    '@/utils/api': { default: async () => ({ data: {} }) },
    '@/stores/user': { useUserStore: () => ({ accessToken: '', refreshAccessToken: async () => '' }) },
    '@/api/performance-testing': {
      getPerfExecution: async () => ({ data: { id: 33, status: 'COMPLETED', summary: {} } }),
      getPerfSamples: async () => ({ data: { samples: [] } }),
      getPerfRequestStats: async () => ({ data: [] }),
      generatePerfReport: async () => ({ data: {} }),
      compareWithBaseline: async () => ({ data: { has_baseline: true, environment: { status: 'same' } } }),
      getPerfRegressionWindows: async id => {
        regressionRequests.push(id)
        return { data: regressionData }
      },
      generatePerfShareLink: async () => ({ data: {} }),
      revokePerfShareLink: async () => ({ data: {} }),
    },
  }, {
    window: { addEventListener() {}, removeEventListener() {} },
    navigator: { clipboard: { writeText: async text => copied.push(text) } },
  })
  return { ...view, regressionRequests, copied }
}

test('report template compiles with regression evidence and copy controls', async () => {
  const filename = resolve(dirname(fileURLToPath(import.meta.url)), '../src/views/performance-testing/ExecutionReport.vue')
  const source = await readFile(filename, 'utf8')
  const { descriptor, errors } = parse(source, { filename })
  assert.deepEqual(errors, [])
  const compiled = compileTemplate({
    source: descriptor.template.content,
    filename,
    id: 'performance-regression-window',
  })
  assert.deepEqual(compiled.errors, [])
  assert.match(descriptor.template.content, /:data="window\.monitor_samples"/)
  assert.match(descriptor.template.content, /copyText\(window\.copy_text\)/)
})

test('report loads observed regression windows and copies their exact time range', async () => {
  const copyText = '2026-05-01T12:00:10+00:00 / 2026-05-01T12:00:20+00:00'
  const window = {
    metric: 'p95_rt', baseline_value: 200, tolerance_pct: 20,
    worst_value: 250, worst_change_pct: 25,
    start_offset: 10, end_offset: 20, copy_text: copyText,
    sample_count: 2, monitor_samples_truncated: false,
    monitor_samples: [
      { ts_offset: 10, sampled_at: '2026-05-01T12:00:10+00:00', p95_rt: 240, cpu_percent: 40 },
      { ts_offset: 20, sampled_at: '2026-05-01T12:00:20+00:00', p95_rt: 250, cpu_percent: 50 },
    ],
  }
  const view = await setupReport({
    has_baseline: true,
    environment: { status: 'same', reason: 'environment_fingerprint_matches' },
    evaluation_status: 'evaluated',
    sample_total: 4,
    windows: [window],
  })
  try {
    await view.mount()

    assert.deepEqual(view.regressionRequests, [33])
    assert.equal(view.state.regressionWindows.value.windows[0].sample_count, 2)
    assert.equal(view.state.regressionWindowMessage.value, '')
    await view.state.copyText(copyText)
    assert.deepEqual(view.copied, [copyText])
  } finally {
    view.dispose()
  }
})

test('report names missing environment evidence instead of claiming a regression', async () => {
  const view = await setupReport({
    has_baseline: true,
    environment: { status: 'unknown', reason: 'environment_fingerprint_missing' },
    evaluation_status: 'environment_unknown',
    sample_total: 0,
    windows: [],
  })
  try {
    await view.mount()

    assert.equal(view.state.regressionWindows.value.windows.length, 0)
    assert.equal(
      view.state.regressionWindowMessage.value,
      'performanceTesting.report.performanceWindow.environmentUnknownDetails',
    )
    assert.equal(
      view.state.environmentMessage('unknown'),
      'performanceTesting.report.performanceWindow.environmentUnknown',
    )
  } finally {
    view.dispose()
  }
})
