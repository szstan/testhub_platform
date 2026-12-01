import assert from 'node:assert/strict'
import { test } from 'node:test'
import { nextTick } from 'vue'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

function monitorConfig({ isStaff = false, isSuperuser = false } = {}) {
  let debugCalls = 0
  const viewPromise = loadSfcSetup('src/views/monitor/MonitorTargetConfigForm.vue', {
    '@element-plus/icons-vue': { Plus: {}, Remove: {}, Refresh: {}, Monitor: {}, Close: {} },
    '@/stores/user': { useUserStore: () => ({ user: { is_staff: isStaff, is_superuser: isSuperuser } }) },
    '@/api/monitor': {
      debugTest: async () => {
        debugCalls++
        return { data: { ok: true } }
      },
    },
  }, {}, { modelValue: { expected_status: 200 }, type: 'HTTP' })
  return viewPromise.then(view => ({ ...view, getDebugCalls: () => debugCalls }))
}

async function selectMode(view, nextMode) {
  // Element Plus v-model updates the ref before emitting the group's change event.
  view.state.mode.value = nextMode
  view.state.onModeChange(nextMode)
  await nextTick()
}

async function enterJsonWithDraft(view, draft) {
  await selectMode(view, 'json')
  view.state.jsonText.value = draft
  view.state.onJsonInput()
}

test('form to debug ignores an empty inactive JSON draft', async () => {
  const view = await monitorConfig()
  try {
    view.state.localData.value.expected_status = 204
    await selectMode(view, 'debug')

    assert.equal(view.state.mode.value, 'debug')
    assert.equal(view.state.jsonError.value, '')
    assert.equal(view.state.localData.value.expected_status, 204)
    assert.match(view.state.debugJson.value, /204/)
  } finally { view.dispose() }
})

test('form to debug keeps current data instead of applying a stale valid JSON draft', async () => {
  const view = await monitorConfig()
  try {
    await enterJsonWithDraft(view, '{"expected_status": 204}')
    await selectMode(view, 'form')
    view.state.setRaw('expected_status', 200)
    assert.equal(view.state.localData.value.expected_status, 200)

    await selectMode(view, 'debug')

    assert.equal(view.state.mode.value, 'debug')
    assert.equal(view.state.localData.value.expected_status, 200)
    assert.match(view.state.debugJson.value, /200/)
  } finally { view.dispose() }
})

test('monitor mode transition matrix only parses when JSON is the source mode', async t => {
  const transitions = [
    { from: 'form', to: 'debug', draft: '{ invalid', expected: { expected_status: 200 } },
    { from: 'debug', to: 'form', draft: '{ invalid', expected: { expected_status: 200 } },
    { from: 'form', to: 'json', expected: { expected_status: 200 } },
    { from: 'debug', to: 'json', expected: { expected_status: 200 } },
    { from: 'json', to: 'form', draft: '{"expected_status": 204, "timeout": 8}', expected: { expected_status: 204, timeout: 8 } },
    { from: 'json', to: 'debug', draft: '{"expected_status": 204, "timeout": 8}', expected: { expected_status: 204, timeout: 8 } },
  ]

  for (const transition of transitions) {
    await t.test(`${transition.from} -> ${transition.to}`, async () => {
      const view = await monitorConfig()
      try {
        if (transition.from === 'debug') {
          await selectMode(view, 'debug')
        } else if (transition.from === 'json') {
          await selectMode(view, 'json')
        }
        if (transition.draft) view.state.jsonText.value = transition.draft
        if (transition.from === 'json') view.state.onJsonInput()

        await selectMode(view, transition.to)

        assert.equal(view.state.mode.value, transition.to)
        assert.deepEqual(JSON.parse(JSON.stringify(view.state.localData.value)), transition.expected)
        if (transition.to === 'json') {
          assert.deepEqual(JSON.parse(view.state.jsonText.value), transition.expected)
        }
      } finally { view.dispose() }
    })
  }
})

test('invalid active JSON stays editable, blocks config, then valid JSON syncs on exit', async () => {
  const view = await monitorConfig()
  try {
    await selectMode(view, 'json')
    view.state.jsonText.value = '{"expected_status":'
    view.state.onJsonInput()
    const invalidDraft = view.state.jsonText.value

    assert.equal(view.state.getConfig(), null)
    assert.equal(view.state.localData.value.expected_status, 200)
    assert.ok(view.state.jsonError.value)
    await selectMode(view, 'form')
    assert.equal(view.state.mode.value, 'json')
    assert.equal(view.state.jsonText.value, invalidDraft)
    assert.ok(view.state.jsonError.value)
    assert.equal(view.state.getConfig(), null)

    view.state.jsonText.value = '{"expected_status": 204}'
    view.state.onJsonInput()
    await selectMode(view, 'debug')
    assert.equal(view.state.mode.value, 'debug')
    assert.equal(view.state.jsonError.value, '')
    assert.equal(view.state.localData.value.expected_status, 204)
    assert.equal(view.events.at(-1)[0], 'update:modelValue')
  } finally { view.dispose() }
})

test('unsaved debug execution remains restricted to staff and superusers', async () => {
  const regular = await monitorConfig()
  const staff = await monitorConfig({ isStaff: true })
  const superuser = await monitorConfig({ isSuperuser: true })
  try {
    assert.equal(regular.state.canDebugUnsaved.value, false)
    await regular.state.runDebugTest()
    assert.equal(regular.getDebugCalls(), 0)
    assert.equal(regular.messages.at(-1).type, 'warning')

    assert.equal(staff.state.canDebugUnsaved.value, true)
    assert.equal(superuser.state.canDebugUnsaved.value, true)
    await staff.state.runDebugTest()
    await superuser.state.runDebugTest()
    assert.equal(staff.getDebugCalls(), 1)
    assert.equal(superuser.getDebugCalls(), 1)
  } finally {
    regular.dispose()
    staff.dispose()
    superuser.dispose()
  }
})
