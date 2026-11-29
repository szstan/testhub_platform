import assert from 'node:assert/strict'
import { test } from 'node:test'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'
import * as executionResults from '../src/views/performance-testing/executeResult.mjs'

async function setupScenarios(overrides = {}) {
  const calls = { preflight: [], execute: [] }
  const view = await loadSfcSetup('src/views/performance-testing/ScenarioList.vue', {
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': { Plus: {}, Search: {}, ArrowDown: {}, Loading: {} },
    '@/api/performance-testing': {
      getPerfProjects: async () => ({ data: [] }),
      getPerfScenarios: async () => ({ data: [] }),
      duplicatePerfScenario: async () => ({}), deletePerfScenario: async () => ({}),
      debugPerfScenario: async () => ({}), setBaselineFromExecution: async () => ({}),
      preflightPerfScenario: async (...args) => {
        calls.preflight.push(args)
        return { data: { passed: true, errors: [], warnings: ['Review load'], estimated: { peak_concurrency: 5 } } }
      },
      executePerfScenario: async (...args) => {
        calls.execute.push(args)
        return { data: { execution: { id: 33 } } }
      },
      ...overrides,
    },
    './shared': { statusTagType: () => '', slaTagType: () => '' },
    './executeResult.mjs': executionResults,
  })
  return { ...view, calls }
}

test('opening performance execution only preflights and explicit confirmation starts exactly once', async () => {
  const view = await setupScenarios()
  try {
    await view.state.openExecute({ id: 12 })
    assert.equal(view.calls.preflight.length, 1)
    assert.equal(view.calls.execute.length, 0)
    assert.equal(view.state.execDialog.value, true)
    assert.equal(view.state.preflight.value.ok, true)
    assert.equal(view.state.preflight.value.estimated.peak_concurrency, 5)
    await view.state.confirmExecute()
    assert.equal(view.calls.execute.length, 1)
    assert.equal(view.state.execDialog.value, false)
    await view.state.confirmExecute()
    assert.equal(view.calls.execute.length, 1)
  } finally { view.dispose() }
})

test('preflight loading or failure cannot launch load even if confirm handler is invoked', async () => {
  const pending = deferred()
  const view = await setupScenarios({ preflightPerfScenario: () => pending.promise })
  try {
    const opening = view.state.openExecute({ id: 12 })
    await view.state.confirmExecute()
    assert.equal(view.calls.execute.length, 0)
    pending.reject(new Error('Preflight unavailable'))
    await opening
    assert.equal(view.state.preflight.value.ok, false)
    await view.state.confirmExecute()
    assert.equal(view.calls.execute.length, 0)
  } finally { view.dispose() }
})

test('duplicate confirmations while launch request is in flight do not create two executions', async () => {
  const pending = deferred()
  let launches = 0
  const view = await setupScenarios({ executePerfScenario: () => { launches++; return pending.promise } })
  try {
    await view.state.openExecute({ id: 12 })
    const starting = view.state.confirmExecute()
    await view.state.confirmExecute()
    assert.equal(launches, 1)
    pending.resolve({ data: { execution: { id: 34 } } })
    await starting
    assert.equal(launches, 1)
  } finally { view.dispose() }
})
