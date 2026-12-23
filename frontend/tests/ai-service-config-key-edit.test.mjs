import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { parse } from '@vue/compiler-sfc'
import { nextTick } from 'vue'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

const componentPath = 'src/views/api-testing/AIServiceConfig.vue'
const config = {
  id: 41,
  name: 'Synthetic config',
  service_type: 'openai',
  role: 'description',
  base_url: 'https://api.example.test/v1',
  model_name: 'synthetic-model',
  max_tokens: 4096,
  temperature: 0.7,
  is_active: true,
}
const editFixture = {
  id: 73,
  name: 'Edit snapshot sentinel',
  service_type: 'deepseek',
  role: 'mock_data',
  base_url: 'https://mock-api.example.test/v7/unusual',
  model_name: 'model-from-edit-sentinel',
  max_tokens: 12345,
  temperature: 1.3,
  is_active: false,
}
const createDefaults = {
  name: '',
  service_type: '',
  role: '',
  api_key: '',
  base_url: '',
  model_name: '',
  max_tokens: 4096,
  temperature: 0.7,
  is_active: true,
}

async function setup(t) {
  const calls = []
  const api = {
    get: async url => { calls.push({ method: 'get', url }); return { data: [] } },
    post: async (url, payload) => { calls.push({ method: 'post', url, payload: { ...payload } }); return { data: { id: 42 } } },
    put: async (url, payload) => { calls.push({ method: 'put', url, payload: { ...payload } }); return { data: { id: config.id } } },
  }
  const harness = await loadSfcSetup(componentPath, {
    '@element-plus/icons-vue': { Plus: {} },
    '@/utils/api': { default: api },
  })
  t.after(harness.dispose)
  const { state } = harness
  state.formRef.value = {
    validate: async () => {
      const keyRequired = state.rules.value.api_key.some(rule => rule.required)
      if (keyRequired && !state.form.api_key?.trim()) throw new Error('API key required')
      return true
    },
    resetFields() {},
    clearValidate() {},
  }
  return { state, calls }
}

function fillRequiredFields(form) {
  Object.assign(form, {
    name: 'Synthetic config',
    service_type: 'openai',
    role: 'description',
    base_url: 'https://api.example.test/v1',
    model_name: 'synthetic-model',
  })
}

function mountElementPlusForm(state) {
  // Element Plus FormItem captures initialValue when the edit dialog first mounts.
  const initialValues = { ...state.form }
  let resetFieldsCalls = 0
  let clearValidateCalls = 0
  state.formRef.value = {
    validate: async () => true,
    resetFields() {
      resetFieldsCalls += 1
      Object.assign(state.form, initialValues)
    },
    clearValidate() {
      clearValidateCalls += 1
    },
  }
  return {
    get resetFieldsCalls() { return resetFieldsCalls },
    get clearValidateCalls() { return clearValidateCalls },
  }
}

test('AI service config create rejects an empty key and submits a supplied key', async t => {
  const { state, calls } = await setup(t)
  state.openCreateDialog()
  fillRequiredFields(state.form)

  await state.saveConfig()
  assert.equal(calls.some(call => call.method === 'post'), false)

  state.form.api_key = 'synthetic-create-key'
  await state.saveConfig()
  const created = calls.find(call => call.method === 'post')
  assert.ok(created)
  assert.equal(created.payload.api_key === 'synthetic-create-key', true, 'create should submit the supplied key')
})

test('AI service config edit keeps a blank key out of the update and sends a supplied rotation key', async t => {
  const { state, calls } = await setup(t)
  state.editConfig({ ...config })
  assert.equal(state.form.api_key === '', true, 'edit should start with a blank key field')
  assert.equal(state.rules.value.api_key.some(rule => rule.required), false)

  await state.saveConfig()
  const retained = calls.find(call => call.method === 'put')
  assert.ok(retained)
  assert.equal(Object.hasOwn(retained.payload, 'api_key'), false)

  state.editConfig({ ...config })
  state.form.api_key = 'synthetic-rotation-key'
  await state.saveConfig()
  const rotated = calls.filter(call => call.method === 'put').at(-1)
  assert.equal(rotated.payload.api_key === 'synthetic-rotation-key', true, 'edit should submit a supplied rotation key')
})

test('AI service config clears unsaved keys on cancel, close, reopen, and create/edit switch', async t => {
  const { state } = await setup(t)
  state.openCreateDialog()
  state.form.api_key = 'synthetic-unsaved-key'

  state.editConfig({ ...config })
  assert.equal(state.form.api_key === '', true, 'switching from create to edit should clear the unsaved key')
  state.form.api_key = 'synthetic-edit-key'
  state.closeDialog()
  assert.equal(state.form.api_key === '', true, 'cancel should clear the unsaved key')
  assert.equal(state.editingConfig.value, null)

  state.openCreateDialog()
  assert.equal(state.form.api_key === '', true, 'reopening create should start with a blank key field')
  state.form.api_key = 'synthetic-close-key'
  state.showCreateDialog.value = false
  await nextTick()
  assert.equal(state.form.api_key === '', true, 'closing the dialog should clear the unsaved key')
  assert.equal(state.editingConfig.value, null)
})

test('AI service config edit-to-add transitions restore every pristine field with Element Plus reset semantics', async t => {
  for (const transition of ['cancel', 'header close', 'successful save']) {
    await t.test(transition, async t => {
      const { state, calls } = await setup(t)
      state.formRef.value = null
      state.editConfig({ ...editFixture, api_key: '' })
      const formRef = mountElementPlusForm(state)

      if (transition === 'cancel') {
        state.closeDialog()
      } else if (transition === 'header close') {
        state.showCreateDialog.value = false
      } else {
        await state.saveConfig()
        assert.equal(calls.some(call => call.method === 'put'), true, 'edit save should reach the mocked update API')
      }

      assert.equal(state.editingConfig.value, null)
      state.openCreateDialog()
      assert.deepEqual({ ...state.form }, createDefaults)
      assert.equal(formRef.resetFieldsCalls, 0, 'form reset must not restore the first edit mount snapshot')
      assert.ok(formRef.clearValidateCalls > 0, 'reset should clear stale field validation state')
    })
  }
})

test('AI service config template gives edit users a leave-blank-to-keep explanation', async () => {
  const source = await readFile(new URL('../src/views/api-testing/AIServiceConfig.vue', import.meta.url), 'utf8')
  const { descriptor, errors } = parse(source)
  assert.deepEqual(errors, [])
  assert.match(descriptor.template.content, /@click="openCreateDialog"/)
  assert.match(descriptor.template.content, /@click="closeDialog"/)
  assert.match(descriptor.template.content, /apiKeyEditHint/)
})
