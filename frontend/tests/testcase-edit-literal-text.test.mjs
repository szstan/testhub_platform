import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

test('opening and saving a testcase preserves literal markup and real newlines in plain-text fields', async t => {
  const text = 'literal <br>, <BR/>, <br /> and "quotes"\n真正换行'
  const updates = []
  const h = await loadSfcSetup('src/views/testcases/TestCaseEdit.vue', {
    '@/utils/api': { default: {
      get: async path => ({ data: path === '/testcases/8/' ? {
        id: 8, title: 'Literal markup testcase', project: { id: 7, can_write: true },
        description: text, preconditions: text, steps: text, expected_result: text,
        priority: 'medium', test_type: 'functional', versions: [],
      } : [] }),
      put: async (_path, payload) => { updates.push({ ...payload }); return { data: {} } },
    } },
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, getSessionGeneration: () => 1 }) },
    'vue-router': { useRoute: () => ({ params: { id: 8 } }), useRouter: () => ({ push() {}, back() {} }) },
  })
  t.after(h.dispose)
  await h.mount()
  for (const key of ['description', 'preconditions', 'steps', 'expected_result']) assert.equal(h.state.form[key], text, key)
  h.state.formRef.value = { validate: callback => callback(true) }
  await h.state.handleSubmit()
  assert.equal(updates.length, 1)
  for (const key of ['description', 'preconditions', 'steps', 'expected_result']) assert.equal(updates[0][key], text, key)
})
