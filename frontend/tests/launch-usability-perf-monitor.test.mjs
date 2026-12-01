import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

const apiImports = {
  'vue-router': {
    useRoute: () => ({ params: { id: '12' }, hash: '' }),
    useRouter: () => ({ push() {} }),
  },
  '@element-plus/icons-vue': {
    ArrowLeft: {}, VideoPause: {}, Document: {}, Refresh: {}, CircleCheck: {}, CircleClose: {},
  },
  './components/MetricCards.vue': { default: {} },
  './components/RealtimeChart.vue': { default: {} },
  './shared': {
    statusTagType: () => 'danger', slaTagType: () => 'info',
    formatDuration: value => String(value), apiError: error => error.message,
  },
  '@/utils/websocket': { buildWebSocketUrl: () => '', issueWebSocketTicket: async () => '' },
}

async function monitorFor(execution, refreshedExecution = execution) {
  return loadSfcSetup('src/views/performance-testing/ExecutionMonitor.vue', {
    ...apiImports,
    '@/api/performance-testing': {
      getPerfExecution: async () => ({ data: refreshedExecution }),
      getPerfRealtime: async () => ({ data: { status: execution.status, samples: [] } }),
      stopPerfExecution: async () => ({}),
      getEngineStatus: async () => ({ data: { websocket: false } }),
      getPerfRunLog: async () => ({ data: { content: '' } }),
      getPerfRequestStats: async () => ({ data: [] }),
      getPerfScenario: async () => ({ data: {} }),
    },
  })
}

test('terminal engine failure is reported before an unevaluated SLA can imply success', async () => {
  const view = await monitorFor({ status: 'FAILED', sla_result: 'NOT_EVALUATED' })
  try {
    await view.state.onFinished('FAILED')
    assert.equal(view.messages.length, 1)
    assert.equal(view.messages[0].type, 'error')
    assert.match(view.messages[0].text, /status\.FAILED/)
  } finally { view.dispose() }
})

test('a terminal event remains authoritative if the refresh response is stale', async () => {
  const view = await monitorFor(
    { status: 'FAILED', sla_result: 'NOT_EVALUATED' },
    { status: 'RUNNING', sla_result: 'NOT_EVALUATED' },
  )
  try {
    await view.state.onFinished('FAILED')
    assert.equal(view.state.execution.status, 'FAILED')
    assert.equal(view.messages[0].type, 'error')
    assert.match(view.messages[0].text, /status\.FAILED/)
  } finally { view.dispose() }
})

test('stopped terminal status is reported before any SLA result', async () => {
  const view = await monitorFor({ status: 'STOPPED', sla_result: 'PASSED' })
  try {
    await view.state.onFinished('STOPPED')
    assert.equal(view.messages.length, 1)
    assert.equal(view.messages[0].type, 'warning')
    assert.match(view.messages[0].text, /status\.STOPPED/)
  } finally { view.dispose() }
})

test('completed execution with a failed SLA remains a warning', async () => {
  const view = await monitorFor({ status: 'COMPLETED', sla_result: 'FAILED' })
  try {
    await view.state.onFinished('COMPLETED')
    assert.equal(view.messages.length, 1)
    assert.equal(view.messages[0].type, 'warning')
    assert.match(view.messages[0].text, /status\.COMPLETED/)
    assert.match(view.messages[0].text, /sla\.FAILED/)
  } finally { view.dispose() }
})

test('monitor config save reads the latest JSON editor value and preserves masked secret fields', async () => {
  const config = { url: 'https://example.test/health', password: '******', timeout: 9 }
  const view = await loadSfcSetup('src/views/monitor/MonitorTargetConfigForm.vue', {
    '@element-plus/icons-vue': { Plus: {}, Remove: {}, Refresh: {}, Monitor: {}, Close: {} },
    '@/stores/user': { useUserStore: () => ({ user: { is_staff: false } }) },
    '@/api/monitor': { debugTest: async () => ({ data: {} }) },
  }, {}, { modelValue: { url: 'https://old.test', password: '******' }, type: 'HTTP' })
  try {
    view.state.mode.value = 'json'
    view.state.jsonText.value = JSON.stringify(config)
    const latest = view.state.getConfig()
    assert.deepEqual(JSON.parse(JSON.stringify(latest)), config)
    assert.equal(view.events.at(-1)[1].password, '******')
  } finally { view.dispose() }
})

test('invalid monitor JSON blocks save while retaining the editable draft', async () => {
  let createCalls = 0
  const view = await loadSfcSetup('src/views/monitor/MonitorTargetConfigForm.vue', {
    '@element-plus/icons-vue': { Plus: {}, Remove: {}, Refresh: {}, Monitor: {}, Close: {} },
    '@/stores/user': { useUserStore: () => ({ user: { is_staff: false } }) },
    '@/api/monitor': { debugTest: async () => ({ data: {} }) },
  }, {}, { modelValue: { url: 'https://old.test' }, type: 'HTTP' })
  try {
    view.state.mode.value = 'json'
    view.state.onModeChange('json')
    view.state.jsonText.value = '{"url":'
    view.state.onJsonInput()
    const draft = view.state.jsonText.value
    const configView = view.state
    const parent = await loadSfcSetup('src/views/monitor/MonitorTargets.vue', {
      'vue-i18n': { useI18n: () => ({ t: key => key }) },
      '@element-plus/icons-vue': { Plus: {}, VideoPlay: {}, Edit: {}, Delete: {}, Monitor: {}, Search: {} },
      './MonitorTargetConfigForm.vue': { default: {} },
      '@/api/monitor': {
        createTarget: async () => { createCalls++ }, updateTarget: async () => {},
        getTargets: async () => ({ data: { results: [], count: 0 } }),
        getTarget: async () => ({ data: {} }), deleteTarget: async () => {},
        checkTargetNow: async () => ({ data: {} }), getChannels: async () => ({ data: [] }),
        getSchedulerStatus: async () => ({ data: { status: 'offline' } }),
      },
    })
    try {
      parent.state.form.name = 'target'
      parent.state.configFormRef.value = { getConfig: () => configView.getConfig() }
      await parent.state.save()
      assert.equal(createCalls, 0)
      assert.equal(configView.jsonText.value, draft)
      assert.ok(configView.jsonError.value)
      assert.equal(parent.state.dialogVisible.value, false)
    } finally { parent.dispose() }
  } finally { view.dispose() }
})

test('monitor save uses child config instead of stale v-model data', async () => {
  let payload
  const view = await loadSfcSetup('src/views/monitor/MonitorTargets.vue', {
    'vue-i18n': { useI18n: () => ({ t: key => key }) },
    '@element-plus/icons-vue': { Plus: {}, VideoPlay: {}, Edit: {}, Delete: {}, Monitor: {}, Search: {} },
    './MonitorTargetConfigForm.vue': { default: {} },
    '@/api/monitor': {
      createTarget: async data => { payload = data }, updateTarget: async () => {},
      getTargets: async () => ({ data: { results: [], count: 0 } }),
      getTarget: async () => ({ data: {} }), deleteTarget: async () => {},
      checkTargetNow: async () => ({ data: {} }), getChannels: async () => ({ data: [] }),
      getSchedulerStatus: async () => ({ data: { status: 'offline' } }),
    },
  })
  try {
    view.state.form.name = 'target'
    view.state.configData.value = { url: 'https://stale.test' }
    view.state.configFormRef.value = { getConfig: () => ({ url: 'https://latest.test', password: '******' }) }
    await view.state.save()
    assert.equal(payload.check_config.url, 'https://latest.test')
    assert.equal(payload.check_config.password, '******')
  } finally { view.dispose() }
})
