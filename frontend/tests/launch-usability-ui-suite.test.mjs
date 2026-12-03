import assert from 'node:assert/strict'
import test from 'node:test'
import { ref } from 'vue'
import { loadSfcSetup, plain, deferred } from './helpers/sfc-setup.mjs'
import * as routes from '../src/utils/ui-project-context.mjs'

async function suitePage(t, overrides = {}) {
  const calls = []
  const scope = { projectId: ref(1), userId: ref(7), projects: ref([{ id: 1 }]), projectsLoading: ref(false), projectsError: ref(false), invalidProject: ref(false), reloadProjects() {} }
  const h = await loadSfcSetup('src/views/ui-automation/suites/SuiteList.vue', {
    '@/composables/useUiProjectContext': { useUiProjectContext: () => scope },
    '@/utils/ui-project-context.mjs': routes,
    '@element-plus/icons-vue': Object.fromEntries(['Plus', 'Search', 'Edit', 'Delete', 'RefreshRight', 'ArrowRight', 'Top', 'Bottom'].map(key => [key, {}])),
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/api/ui_automation': {
      getTestSuites: async () => ({ data: { results: [], count: 0 } }),
      getTestCases: async () => ({ data: { results: [], count: 0 } }),
      createTestSuite: async body => { calls.push(['create', plain(body)]); return { data: { id: 44 } } },
      updateTestSuite: async (id, body) => { calls.push(['update', id, plain(body)]); return { data: {} } },
      deleteTestSuite: async () => ({}), runTestSuite: async () => ({}),
      getTestSuiteTestCases: async id => { calls.push(['get-members', id]); return { data: [{ test_case: { id: 9 } }] } },
      addTestCaseToTestSuite: async (...args) => { calls.push(['add-member', ...plain(args)]); return { data: {} } },
      removeTestCaseFromTestSuite: async (...args) => { calls.push(['remove-member', ...plain(args)]); return { data: {} } },
      ...overrides,
    },
  })
  t.after(h.dispose)
  Object.assign(h.state.createForm, { name: 'Ordered suite', description: 'Description' })
  h.state.showCreateDialog.value = true
  return { ...h, calls, scope }
}

test('late suite A save cannot close a newly opened suite B editor', async t => {
  const pending = deferred()
  const h = await suitePage(t, { updateTestSuite: async () => pending.promise })
  h.state.isEditing.value = true
  h.state.currentSuiteId.value = 44
  const saving = h.state.handleCreate()
  await new Promise(resolve => setImmediate(resolve))
  h.state.showCreateDialog.value = false
  h.state.resetForm()
  h.state.isEditing.value = true
  h.state.currentSuiteId.value = 45
  h.state.createForm.name = 'Suite B draft'
  h.state.showCreateDialog.value = true
  pending.resolve({ data: {} })
  await saving
  assert.equal(h.state.showCreateDialog.value, true)
  assert.equal(h.state.currentSuiteId.value, 45)
  assert.equal(h.state.createForm.name, 'Suite B draft')
})

test('editing a suite can atomically clear its last member with one metadata request', async t => {
  const h = await suitePage(t)
  h.state.isEditing.value = true
  h.state.currentSuiteId.value = 44
  h.state.selectedTestCases.value = []
  await h.state.handleCreate()
  assert.deepEqual(h.calls, [['update', 44, { project: 1, name: 'Ordered suite', description: 'Description', test_case_ids: [] }]])
  assert.equal(h.state.showCreateDialog.value, false)
})

test('ordered replacement never deletes and adds members through separate requests', async t => {
  const h = await suitePage(t)
  h.state.isEditing.value = true
  h.state.currentSuiteId.value = 44
  h.state.selectedTestCases.value = [{ id: 2 }, { id: 1 }]
  await h.state.handleCreate()
  assert.deepEqual(h.calls, [['update', 44, { project: 1, name: 'Ordered suite', description: 'Description', test_case_ids: [2, 1] }]])
})

test('new suite metadata and selected cases are persisted together', async t => {
  const h = await suitePage(t)
  h.state.selectedTestCases.value = [{ id: 2 }, { id: 1 }]
  await h.state.handleCreate()
  assert.deepEqual(h.calls, [['create', { project: 1, name: 'Ordered suite', description: 'Description', test_case_ids: [2, 1] }]])
})

test('rejected atomic save keeps the dialog and selected draft for correction', async t => {
  const h = await suitePage(t, { updateTestSuite: async () => { throw Object.assign(new Error('active suite fixture'), { response: { status: 400 } }) } })
  h.state.isEditing.value = true
  h.state.currentSuiteId.value = 44
  h.state.selectedTestCases.value = [{ id: 2 }]
  await h.state.handleCreate()
  assert.equal(h.state.showCreateDialog.value, true)
  assert.deepEqual(plain(h.state.selectedTestCases.value), [{ id: 2 }])
  assert.equal(h.state.createForm.name, 'Ordered suite')
  assert.ok(h.messages.some(message => message.type === 'error'))
  assert.equal(h.state.saving.value, false)
})
