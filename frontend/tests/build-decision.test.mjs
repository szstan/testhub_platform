import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

const router = { useRouter: () => ({ push() {} }) }

test('build and version reviews discard stale results, clear old approvals on error and recover', async t => {
  let resolveFirst
  let fail = false
  const h = await loadSfcSetup('src/views/executions/BuildDecision.vue', {
    'vue-router': router,
    '@/api/executions': {
      listExecutionBuilds: async () => ({ data: { results: [{ id: 1 }, { id: 2, version: 3 }] } }),
      getBuildDecision: async (build, scope) => {
        if (build === 1) return new Promise(resolve => { resolveFirst = resolve })
        if (fail) throw new Error('offline')
        return { data: { build, scope, version: 3, rows: [], verdict: 'incomplete' } }
      },
    },
  })
  t.after(h.dispose)
  await h.mount()
  const s = h.state
  const stale = s.choose(1)
  await s.choose(2)
  s.scope.value = 'version'
  await s.load()
  resolveFirst({ data: { build: 1, scope: 'build', rows: [], verdict: 'review' } })
  await stale
  assert.equal(s.data.value.build, 2)
  assert.equal(s.data.value.scope, 'version')
  fail = true
  await s.load()
  assert.equal(s.data.value, null)
  assert.equal(s.error.value, true)
  fail = false
  await s.refresh()
  assert.equal(s.data.value.verdict, 'incomplete')
  await s.choose(null)
  assert.equal(s.data.value, null)
})

test('CI comparison is not a release verdict and cannot replace a newer selection', async t => {
  let resolveOld
  const h = await loadSfcSetup('src/views/executions/QualityLoop.vue', {
    'vue-router': router, './BuildDecision.vue': { default: {} },
    '@/api/executions': {
      getExecutionMetrics: async () => ({ data: {} }), importExecutionResults: async () => ({}),
      evaluateExecutionReleaseGate: async () => ({ data: { passed: true } }),
      compareExecutionJobs: async (id, baseline) => id === 2 ? new Promise(resolve => { resolveOld = resolve })
        : { data: { current_job_id: id, baseline_job_id: baseline } },
    },
  })
  t.after(h.dispose)
  const s = h.state
  const old = s.compareSeries(2, 1)
  await s.compareSeries(4, 3)
  resolveOld({ data: { current_job_id: 2 } })
  await old
  assert.equal(s.comparison.value.current_job_id, 4)
  assert.equal(s.gateResult.value, null)
  await s.evaluateGate()
  assert.equal(s.gateResult.value.passed, true)
  s.gateForm.value.jobId = 5
  assert.equal(s.gateResult.value, null)
  assert.equal(s.comparison.value, null)
})
