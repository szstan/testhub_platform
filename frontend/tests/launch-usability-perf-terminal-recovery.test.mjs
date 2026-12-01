import assert from 'node:assert/strict'
import test from 'node:test'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

for (const status of ['FAILED', 'COMPLETED']) {
  test(`terminal ${status} survives a failed detail refresh without an unhandled rejection or false success`, async t => {
    const h = await loadSfcSetup('src/views/performance-testing/ExecutionMonitor.vue', {
      'vue-router': { useRoute: () => ({ params: { id: '12' }, hash: '' }), useRouter: () => ({ push() {} }) },
      '@element-plus/icons-vue': { ArrowLeft: {}, VideoPause: {}, Document: {}, Refresh: {}, CircleCheck: {}, CircleClose: {} },
      './components/MetricCards.vue': { default: {} }, './components/RealtimeChart.vue': { default: {} },
      './shared': { statusTagType: () => 'danger', slaTagType: () => 'info', formatDuration: () => '', apiError: error => error.message },
      '@/utils/websocket': { buildWebSocketUrl: () => '', issueWebSocketTicket: async () => '' },
      '@/api/performance-testing': {
        getPerfExecution: async () => { throw new Error('terminal refresh unavailable') },
        getPerfRealtime: async () => ({ data: {} }), stopPerfExecution: async () => ({}),
        getEngineStatus: async () => ({ data: {} }), getPerfRunLog: async () => ({ data: { content: '' } }),
        getPerfRequestStats: async () => ({ data: [] }), getPerfScenario: async () => ({ data: {} }),
      },
    })
    t.after(h.dispose)
    h.state.execution.status = 'RUNNING'
    h.state.execution.sla_result = 'PASSED'
    await h.state.onFinished(status)
    assert.equal(h.state.execution.status, status)
    assert.equal(h.messages.some(message => message.type === 'success'), false)
    assert.ok(h.messages.some(message => message.type === (status === 'FAILED' ? 'error' : 'warning')))
  })
}
