import assert from 'node:assert/strict'
import { test } from 'node:test'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'
import { fetchAllApiPages } from '../src/utils/api-test-case-pagination.mjs'
import * as adoption from '../src/utils/generated-case-adoption.mjs'

const icons = Object.fromEntries(['Plus', 'Search', 'Delete', 'Edit', 'Refresh', 'List', 'Sort', 'DocumentCopy'].map(name => [name, {}]))
const project = { id: 1, name: 'Writer project', can_write: true }
const a = { id: 32, name: 'Version A', description: 'A saved', is_baseline: false, projects: [project], can_write: true }
const b = { ...a, id: 33, name: 'Version B', description: 'B saved' }
const turn = () => new Promise(resolve => setImmediate(resolve))

async function version(t, send = async () => ({ data: {} })) {
  const writes = []
  const h = await loadSfcSetup('src/views/versions/VersionList.vue', {
    '@/utils/api': { default: { get: async path => ({ data: path === '/projects/all/' ? [project] : { results: [a, b], count: 2 } }), put: async (path, data) => { writes.push([path, plain(data)]); return send() }, post: async () => ({ data: {} }) } },
    '@element-plus/icons-vue': icons, dayjs: { default: () => ({ format: () => '' }) }
  })
  t.after(h.dispose)
  await h.mount()
  return { ...h, writes }
}

test('version validation cannot write a newly opened record', async t => {
  const validation = deferred()
  const h = await version(t)
  h.state.editVersion(a)
  h.state.versionFormRef.value = { validate: () => validation.promise }
  const saving = h.state.saveVersion()
  h.state.versionDialogVisible.value = false
  h.state.editVersion(b)
  h.state.versionForm.description = 'B unsaved'
  validation.resolve(true)
  await saving
  assert.deepEqual(h.writes, [])
  assert.equal(h.state.versionDialogVisible.value, true)
  assert.equal(h.state.versionForm.description, 'B unsaved')
})

test('late version ACK preserves a later dialog and its draft', async t => {
  const response = deferred()
  const h = await version(t, () => response.promise)
  h.state.editVersion(a)
  h.state.versionFormRef.value = { validate: async () => true }
  const saving = h.state.saveVersion()
  await turn()
  h.state.versionDialogVisible.value = false
  h.state.editVersion(b)
  h.state.versionForm.description = 'B unsaved'
  response.resolve({ data: {} })
  await saving
  assert.equal(h.writes[0][0], '/versions/32/')
  assert.equal(h.state.versionDialogVisible.value, true)
  assert.equal(h.state.versionForm.description, 'B unsaved')
})

test('version duplicate submission and unmounted validation cannot create extra writes', async t => {
  const validation = deferred()
  const h = await version(t)
  h.state.editVersion(a)
  h.state.versionFormRef.value = { validate: () => validation.promise }
  const first = h.state.saveVersion()
  const second = h.state.saveVersion()
  h.dispose()
  validation.resolve(true)
  await Promise.all([first, second])
  assert.deepEqual(h.writes, [])
})

test('failed current version save preserves its draft and permits one successful retry', async t => {
  let attempts = 0
  const h = await version(t, async () => { if (++attempts === 1) throw new Error('offline'); return { data: {} } })
  h.state.editVersion(a)
  h.state.versionForm.description = 'Retry this draft'
  h.state.versionFormRef.value = { validate: async () => true }
  await h.state.saveVersion()
  assert.equal(h.state.versionDialogVisible.value, true)
  assert.equal(h.state.versionForm.description, 'Retry this draft')
  assert.equal(h.state.saving.value, false)
  await h.state.saveVersion()
  assert.equal(h.state.versionDialogVisible.value, false)
  assert.equal(h.writes.length, 2)
  assert.deepEqual(h.writes[0], h.writes[1])
})

test('manual case creation blocks readonly choices and retains its draft across project-options failure and retry', async t => {
  let mode = 'readonly'
  const writes = []
  const h = await loadSfcSetup('src/views/testcases/TestCaseForm.vue', {
    '@/utils/api': { default: {
      get: async () => { if (mode === 'failed') throw new Error('offline'); return { data: [{ ...project, can_write: mode === 'writer' }] } },
      post: async (path, data) => { writes.push([path, plain(data)]); return { data: {} } }
    } },
    'vue-router': { useRouter: () => ({ push() {} }) }
  })
  t.after(h.dispose)
  await h.state.fetchProjects()
  h.state.form.project_id = 1
  h.state.form.title = 'Retained draft'
  h.state.formRef.value = { validate: callback => callback(true) }
  await h.state.handleSubmit()
  assert.deepEqual(writes, [])
  mode = 'failed'
  await h.state.fetchProjects()
  assert.ok(h.state.projectOptionsError.value)
  assert.equal(h.state.form.title, 'Retained draft')
  mode = 'writer'
  await h.state.fetchProjects()
  assert.equal(h.state.projectOptionsError.value, '')
  await h.state.handleSubmit()
  assert.equal(writes.length, 1)
  assert.equal(writes[0][1].title, 'Retained draft')
})

for (const component of ['testcases/TestCaseForm', 'testcases/TestCaseEdit', 'requirement-analysis/TaskDetail', 'requirement-analysis/GeneratedTestCaseList']) {
  test(`${component} offers only complete writable project choices`, async t => {
    const choices = [...Array.from({ length: 25 }, (_, index) => ({ id: index + 1, name: `Project ${index + 1}`, can_write: true })), { id: 101, name: 'Viewer only', can_write: false }]
    const calls = []
    const h = await loadSfcSetup(`src/views/${component}.vue`, {
      '@/utils/api': { default: { get: async (path, options = {}) => {
        calls.push({ path, options })
        if (path !== '/projects/all/') throw new Error(`Unexpected project endpoint: ${path}`)
        return { data: choices }
      } } },
      '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, getSessionGeneration: () => 1 }) },
      'vue-router': { useRoute: () => ({ params: {}, query: {} }), useRouter: () => ({ push() {}, back() {} }) },
      '@element-plus/icons-vue': icons,
      '@/utils/generated-case-adoption.mjs': adoption,
      xlsx: { utils: {}, writeFile() {} }
    })
    t.after(h.dispose)
    if (h.state) {
      await h.state.fetchProjects()
      assert.deepEqual(plain(h.state.projects.value).map(row => row.id), choices.slice(0, 25).map(row => row.id))
    } else {
      const vm = { ...h.component.data(), $t: key => key }
      for (const [name, method] of Object.entries(h.component.methods)) vm[name] = method.bind(vm)
      for (const [name, getter] of Object.entries(h.component.computed || {})) Object.defineProperty(vm, name, { get: () => getter.call(vm) })
      if (component.endsWith('TaskDetail')) await vm.beginAdoption(['TC-001'])
      else await vm.fetchProjects()
      const options = component.endsWith('GeneratedTestCaseList') ? vm.writableProjects : vm.projects
      assert.equal(calls[0].path, '/projects/all/')
      assert.deepEqual(plain(options).map(row => row.id), choices.slice(0, 25).map(row => row.id))
    }
  })
}

test('generated adoption exposes a visible retry state when writable project loading fails', async t => {
  const h = await loadSfcSetup('src/views/requirement-analysis/GeneratedTestCaseList.vue', {
    '@/utils/api': { default: { get: async () => { throw new Error('offline') } } },
    '@/utils/generated-case-adoption.mjs': adoption,
    'vue-router': { useRouter: () => ({ push() {} }) }
  })
  t.after(h.dispose)
  const vm = { ...h.component.data(), $t: key => key }
  for (const [name, method] of Object.entries(h.component.methods)) vm[name] = method.bind(vm)
  await vm.fetchProjects()
  assert.equal(vm.projectsLoadError, 'generatedTestCases.fetchProjectsFailed')
  assert.deepEqual(plain(vm.projects), [])
})

test('suite membership retry converges after the first committed response is lost', async t => {
  let saved = [1, 2]
  let attempts = 0
  const h = await loadSfcSetup('src/views/testsuites/TestSuiteList.vue', {
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    '@/utils/api-test-case-pagination.mjs': { fetchAllApiPages },
    '@/api/test-suites': {
      listTestSuites: async () => ({ data: [] }), listTestSuiteCases: async () => ({ data: [] }), createTestSuite: async () => {}, deleteTestSuite: async () => {},
      addTestSuiteCases: async (_id, ids) => { saved.push(...ids.filter(id => !saved.includes(id))) },
      removeTestSuiteCase: async (_id, id) => { if (!saved.includes(id)) throw new Error('404'); saved = saved.filter(value => value !== id); if (++attempts === 1) throw new Error('response lost') },
      reorderTestSuiteCases: async (_id, rows) => { saved = rows.map(row => row.test_case_id) },
      updateTestSuite: async (_id, data) => { saved = [...data.test_case_ids]; if (++attempts === 1) throw new Error('response lost'); return { data: {} } }
    },
    '@element-plus/icons-vue': icons, dayjs: { default: () => ({ format: () => '' }) }
  })
  t.after(h.dispose)
  h.state.selectedSuite.value = { id: 3 }
  h.state.currentCaseIds.value = [1, 2]
  h.state.selectedCaseIds.value = [3]
  h.state.casesDialogVisible.value = true
  await h.state.saveCases()
  assert.equal(h.state.casesDialogVisible.value, true)
  await h.state.saveCases()
  assert.equal(h.state.casesDialogVisible.value, false)
  assert.deepEqual(saved, [3])
})

test('review selector clears stale rows on a failed page and retries the requested page', async t => {
  let failed = true
  const calls = []
  const h = await loadSfcSetup('src/views/reviews/ReviewForm.vue', {
    '@/utils/api': { default: { get: async (url, options = {}) => {
      calls.push({ url, params: options.params })
      assert.equal(url, '/testcases/')
      assert.equal(options.params.page, 2)
      if (failed) throw new Error('page2 offline')
      return { data: { results: [{ id: 21, title: 'Page 2' }], count: 21 } }
    } } },
    'vue-router': { useRoute: () => ({ params: {}, query: {} }), useRouter: () => ({ push() {}, back() {} }) },
    '@element-plus/icons-vue': icons, 'lodash-es': { debounce: fn => fn }
  })
  t.after(h.dispose)
  h.state.form.projects = [1]
  h.state.testcases.value = [{ id: 1, title: 'Old page' }]
  h.state.selectedTestcases.value = [{ id: 1, title: 'Selected from old page' }]
  h.state.currentPage.value = 2
  await h.state.fetchTestcases([1])
  assert.deepEqual(plain(h.state.testcases.value), [])
  assert.ok(h.state.testcaseLoadError.value)
  assert.equal(h.state.currentPage.value, 2)
  failed = false
  await h.state.fetchTestcases([1])
  assert.equal(h.state.testcaseLoadError.value, '')
  assert.deepEqual(plain(h.state.testcases.value).map(row => row.id), [21])
  assert.deepEqual(plain(h.state.selectedTestcases.value).map(row => row.id), [1])
})
