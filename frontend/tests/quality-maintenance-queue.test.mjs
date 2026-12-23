import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const icons = { Refresh: {} }

test('profile screen requests a bounded selected maintenance window and exposes returned signals', async t => {
  const calls = []
  const queueRows = [{
    profile: { id: 9, source_type: 'API', test_key: 'checkout.payment', name: 'Payment', environment_fingerprint: 'staging' },
    signals: ['PENDING_REVIEW', 'NO_EFFECTIVE_ASSERTIONS'],
    stability: {
      7: { passes: 2, failures: 1, status: 'INSUFFICIENT_DATA' },
      30: { passes: 8, failures: 2, status: 'STABLE' },
      90: { passes: 20, failures: 3, status: 'FLAKY' }
    },
    consecutive_failure_runs: 0,
    retry_failed_runs: 2,
    retry_recovered_runs: 1,
    last_success_at: '2026-06-10T10:00:00Z',
    assigned_owner_name: 'alice',
    defect_title: 'Payment regression',
    pending_review: true,
    assertion_status: 'NONE_RECORDED',
    evidence: { state: 'AVAILABLE', count: 1 },
    review: { id: 44 },
    cluster_id: 55
  }]
  const api = {
    createQualityQuarantine: async () => ({ data: {} }),
    getQualityMaintenanceQueue: async params => {
      calls.push(plain(params))
      return { data: { count: 1, results: queueRows } }
    },
    getQualityProfileHistory: async () => ({ data: { results: [] } }),
    getQualityProfiles: async () => ({ data: { results: [] } }),
    getQualityQuarantines: async () => ({ data: { results: [] } }),
    releaseQualityQuarantine: async () => ({ data: {} })
  }
  const h = await loadSfcSetup('src/views/quality-intelligence/ProfileQuarantine.vue', {
    '@element-plus/icons-vue': icons,
    '@/api/quality-intelligence': api
  })
  t.after(h.dispose)
  await h.mount()
  await h.state.loadMaintenanceQueue()
  assert.deepEqual(calls.at(-1), { days: 30, page: 1, page_size: 20 })
  assert.equal(h.state.maintenanceRows.value[0].review.id, 44)
  h.state.maintenanceDays.value = 7
  await h.state.resetAndLoadMaintenance()
  assert.deepEqual(calls.at(-1), { days: 7, page: 1, page_size: 20 })
})

test('failure cluster history loads safe evidence and review records for the selected cluster', async t => {
  const calls = []
  const cluster = { id: 12, source_type: 'CI', project_type: 'PROJECT', project_id: '4', test_key: 'checkout.payment', signature: 'same', resolved_at: null }
  const entries = [{
    failure: { id: 88, taxonomy_code: 'TEST', classifier: 'HUMAN', reviewed_at: '2026-06-10T10:00:00Z', created_at: '2026-06-10T10:00:00Z' },
    run: { id: 31 },
    item: { id: 52, test_key: 'checkout.payment' },
    evidence: [{ id: 66, evidence_type: 'TRACE', availability: 'REDACTED', source_uri: '', snippet: 'safe trace summary' }],
    review_history: [{ id: 77, previous_taxonomy: 'PRODUCT', new_taxonomy: 'TEST' }]
  }]
  const h = await loadSfcSetup('src/views/quality-intelligence/FailureClusters.vue', {
    '@element-plus/icons-vue': icons,
    '@/utils/api': { default: { get: async path => path === '/projects/all/' ? { data: [] } : { data: {} } } },
    '@/api/quality-intelligence': {
      assignQualityFailureCluster: async () => ({ data: cluster }),
      createQualityFailureDefect: async () => ({ data: cluster }),
      getQualityFailureClusterHistory: async (id, params) => {
        calls.push([id, plain(params)])
        return { data: { count: 1, results: entries } }
      },
      getQualityFailureClusters: async () => ({ data: { count: 1, results: [cluster] } }),
      linkQualityFailureDefect: async () => ({ data: cluster }),
      mapQualityFailureClusterProject: async () => ({ data: cluster })
    }
  })
  t.after(h.dispose)
  await h.mount()
  await h.state.openHistory(cluster)
  assert.deepEqual(calls, [[12, { page: 1, page_size: 20 }]])
  assert.equal(h.state.historyRows.value[0].evidence[0].availability, 'REDACTED')
  assert.equal(h.state.historyRows.value[0].review_history[0].new_taxonomy, 'TEST')
  assert.equal(h.state.historyTotal.value, 1)
})
