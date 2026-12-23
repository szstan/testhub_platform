import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileTemplate, parse } from '@vue/compiler-sfc'

import { loadSfcSetup, deferred, plain } from './helpers/sfc-setup.mjs'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const icons = { Plus: {}, Search: {}, Edit: {}, Delete: {}, Document: {}, Operation: {}, Folder: {}, Warning: {}, View: {}, EditPen: {}, Download: {} }

test('changed UI automation templates compile', async () => {
  for (const relativePath of [
    'src/views/ui-automation/page-objects/PageObjectManager.vue',
    'src/views/ui-automation/elements/ElementList.vue',
    'src/views/ui-automation/scripts/ScriptList.vue',
  ]) {
    const filename = resolve(frontend, relativePath)
    const source = await readFile(filename, 'utf8')
    const { descriptor, errors } = parse(source, { filename })
    assert.deepEqual(errors, [])
    const compiled = compileTemplate({ source: descriptor.template.content, filename, id: relativePath })
    assert.deepEqual(compiled.errors, [])
  }
})

test('new UI automation request states have English and Chinese labels', async () => {
  const [english, chinese] = await Promise.all([
    readFile(resolve(frontend, 'src/locales/lang/en/ui-automation.js'), 'utf8'),
    readFile(resolve(frontend, 'src/locales/lang/zh-cn/ui-automation.js'), 'utf8'),
  ])
  for (const key of ['revisionMismatch', 'loadPageObjectsFailed', 'loadPageObjectElementsFailed', 'loadAvailableElementsFailed']) {
    assert.match(english, new RegExp(`${key}:`))
    assert.match(chinese, new RegExp(`${key}:`))
  }
})

const scriptListApi = overrides => ({
  getUiProjects: async () => ({ data: [{ id: 7, name: 'Project seven' }] }),
  getTestScripts: async () => ({ data: { count: 1, results: [{ id: 21, project: { id: 7, name: 'Project seven' }, name: 'Checkout', content: 'current', revision: 2 }] } }),
  updateTestScript: async () => ({ data: {} }),
  getTestScriptRevisions: async () => ({ data: { results: [] } }),
  rollbackTestScript: async () => ({ data: { revision: 3 } }),
  deleteTestScript: async () => ({ data: {} }),
  ...overrides,
})

const emptyResponse = async () => ({ data: [] })
async function setup(t, component, overrides = {}) {
  const h = await loadSfcSetup(`src/views/ui-automation/${component}.vue`, {
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/api/ui_automation': {
      getUiProjects: emptyResponse,
      getPageObjects: emptyResponse,
      createPageObject: emptyResponse,
      updatePageObject: emptyResponse,
      deletePageObject: emptyResponse,
      generatePageObjectCode: emptyResponse,
      getPageObjectElements: emptyResponse,
      createPageObjectElement: emptyResponse,
      updatePageObjectElement: emptyResponse,
      deletePageObjectElement: emptyResponse,
      getElements: emptyResponse,
      createElement: emptyResponse,
      updateElement: emptyResponse,
      deleteElement: emptyResponse,
      getElementDetail: emptyResponse,
      getElementImpact: emptyResponse,
      getLocatorStrategies: emptyResponse,
      getTestScripts: emptyResponse,
      updateTestScript: emptyResponse,
      getTestScriptRevisions: emptyResponse,
      rollbackTestScript: emptyResponse,
      deleteTestScript: emptyResponse,
      ...overrides,
    },
    '@/utils/script-download.mjs': { downloadScriptFile() {} },
  })
  t.after(h.dispose)
  return h.state
}

test('page object manager edits a reusable component through the project-scoped API', async t => {
  const updates = []
  const manager = await loadSfcSetup('src/views/ui-automation/page-objects/PageObjectManager.vue', {
    '@element-plus/icons-vue': icons,
    '@/api/ui_automation': {
      getUiProjects: async () => ({ data: [] }),
      getPageObjects: async () => ({ data: [] }),
      createPageObject: async () => ({ data: {} }),
      updatePageObject: async (id, data) => { updates.push({ id, data }); return { data: {} } },
      deletePageObject: async () => ({ data: {} }),
      generatePageObjectCode: async () => ({ data: { code: '' } }),
      getPageObjectElements: async () => ({ data: [] }),
      createPageObjectElement: async () => ({ data: {} }),
      updatePageObjectElement: async () => ({ data: {} }),
      deletePageObjectElement: async () => ({ data: {} }),
      getElements: async () => ({ data: [] }),
    },
  })
  t.after(manager.dispose)
  manager.state.projectId.value = 7
  manager.state.pageObjects.value = [{ id: 9, project: 7 }]
  manager.state.editFormRef.value = { validate: async () => true }
  manager.state.editPageObject({ id: 9, name: 'Login', class_name: 'LoginPage', url_pattern: '/login', description: 'shared page' })
  manager.state.editForm.name = 'Account Login'
  await manager.state.handleUpdate()

  assert.deepEqual(plain(updates), [{ id: 9, data: {
    name: 'Account Login', class_name: 'LoginPage', url_pattern: '/login', description: 'shared page',
  } }])
  assert.equal(manager.state.showEditDialog.value, false)
  const source = await readFile(resolve(frontend, 'src/views/ui-automation/page-objects/PageObjectManager.vue'), 'utf8')
  assert.match(source, /publicComponentNotice/)
  assert.match(source, /@click="handleUpdate"/)
})

test('locator impact view loads scoped relationship data and calls out static blind spots', async t => {
  const impact = {
    element_id: 4,
    project_id: 7,
    page_objects: [{ id: 8, name: 'Checkout', method_names: ['submit'] }],
    scripts: [{ id: 21, name: 'Checkout flow', references: ['script_step_element'] }],
    test_cases: [{ id: 30, name: 'Submit order', step_numbers: [2] }],
    test_suites: [{ id: 44, name: 'Smoke', references: ['suite_case'] }],
    coverage: { source: 'declared_foreign_keys', static_code_analysis: false, blind_spots: ['inline_code_locator'] },
  }
  let requestedElement
  const page = await loadSfcSetup('src/views/ui-automation/elements/ElementList.vue', {
    '@element-plus/icons-vue': icons,
    '@/api/ui_automation': {
      getUiProjects: async () => ({ data: [] }),
      getElements: async () => ({ data: [] }),
      createElement: async () => ({ data: {} }),
      updateElement: async () => ({ data: {} }),
      deleteElement: async () => ({ data: {} }),
      getElementDetail: async () => ({ data: {} }),
      getElementImpact: async id => { requestedElement = id; return { data: impact } },
      getLocatorStrategies: async () => ({ data: [] }),
    },
  })
  t.after(page.dispose)

  page.state.projectId.value = 7
  page.state.elements.value = [{ id: 4, project_id: 7 }]
  await page.state.showLocatorImpact({ id: 4, project_id: 7 })
  assert.equal(requestedElement, 4)
  assert.deepEqual(page.state.locatorImpact.value, impact)
  assert.equal(page.state.showImpactDialog.value, true)
  const source = await readFile(resolve(frontend, 'src/views/ui-automation/elements/ElementList.vue'), 'utf8')
  assert.match(source, /@click="showLocatorImpact\(row\)"/)
  assert.match(source, /impactBlindSpotText/)
})

test('script revision history hides snapshots and confirmation fences rollback to the displayed revision', async t => {
  const rollbacks = []
  let revisionReadCount = 0
  const script = { id: 21, project: { id: 7, name: 'Project seven' }, name: 'Checkout', content: 'current', revision: 2 }
  const api = scriptListApi({
    getTestScripts: async () => ({ data: { count: 1, results: [script] } }),
    getTestScriptRevisions: async () => {
      revisionReadCount += 1
      return { data: { results: [{ id: 5, script_id: 21, revision: 2, previous_revision: 1, action: 'edit', changed_by_name: 'qa', created_at: '2026-01-01T00:00:00Z', changed_fields: ['content'] }] } }
    },
    rollbackTestScript: async (id, data) => { rollbacks.push({ id, data }); return { data: { revision: 3 } } },
  })
  const list = await loadSfcSetup('src/views/ui-automation/scripts/ScriptList.vue', {
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/api/ui_automation': api,
    '@/utils/script-download.mjs': { downloadScriptFile() {} },
  })
  t.after(list.dispose)
  await list.mount()

  await list.state.openRevisionHistory(script)
  await list.state.rollbackToRevision(list.state.scriptRevisions.value[0])

  assert.deepEqual(plain(rollbacks), [{ id: 21, data: { history_id: 5, target_revision: 1, expected_revision: 2 } }])
  assert.equal(revisionReadCount, 2)
  assert.equal(list.state.historyScript.value.revision, 3)
  const source = await readFile(resolve(frontend, 'src/views/ui-automation/scripts/ScriptList.vue'), 'utf8')
  assert.match(source, /revisionHistoryNotice/)
  assert.match(source, /rollbackConfirm/)
  assert.match(source, /history_id: frozenRow\.id/)
  assert.match(source, /target_revision: targetRevision/)
  assert.match(source, /expected_revision: history\.revision/)
})

test('rollback conflict remains visible and does not trigger a blind retry', async t => {
  const errors = []
  const list = await loadSfcSetup('src/views/ui-automation/scripts/ScriptList.vue', {
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/api/ui_automation': scriptListApi({
      rollbackTestScript: async () => { throw Object.assign(new Error('conflict'), { response: { status: 409, data: { error: 'script_revision_conflict' } } }) },
    }),
    '@/utils/script-download.mjs': { downloadScriptFile() {} },
  }, {
    confirm: async () => true,
  })
  t.after(list.dispose)
  list.state.selectedProject.value = 7
  list.state.scripts.value = [{ id: 21, project: { id: 7 }, name: 'Checkout', revision: 3 }]
  list.state.showRevisionDialog.value = true
  list.state.historyScript.value = { id: 21, project: { id: 7 }, name: 'Checkout', revision: 3 }
  list.state.scriptRevisions.value = [{ id: 5, script_id: 21, previous_revision: 1 }]
  const originalError = list.messages.filter(message => message.type === 'error')
  await list.state.rollbackToRevision(list.state.scriptRevisions.value[0])
  errors.push(...list.messages.filter(message => message.type === 'error').slice(originalError.length))

  assert.equal(errors.length, 1)
  assert.match(errors[0].text, /rollbackConflict/)
})

test('ScriptList fences project and page requests, clears failed results, and retries the current query', async t => {
  const stale = deferred()
  const calls = []
  let failPageTwo = true
  const list = await setup(t, 'scripts/ScriptList', {
    getTestScripts: async params => {
      calls.push({ ...params })
      if (params.project === 1) return stale.promise
      if (params.page === 2 && failPageTwo) throw new Error('page unavailable')
      return { data: { count: 22, results: [{ id: params.project * 100 + params.page, project: params.project, revision: 1 }] } }
    },
  })
  list.selectedProject.value = 1
  const oldRequest = list.loadScripts()
  list.selectedProject.value = 2
  await list.onProjectChange()
  stale.resolve({ data: { count: 1, results: [{ id: 101, project: 1 }] } })
  await oldRequest
  assert.deepEqual([list.scripts.value[0].id, list.scripts.value[0].project, list.scriptLoadError.value], [201, 2, false])

  list.currentPage.value = 2
  await list.loadScripts()
  // Do not clamp the pager to page 1 during a page-2 error; retry must reload page 2.
  assert.deepEqual([list.scripts.value.length, list.total.value, list.scriptLoadError.value], [0, 22, true])
  failPageTwo = false
  await list.loadScripts()
  assert.deepEqual([list.scripts.value[0].id, list.currentPage.value, list.scriptLoadError.value], [202, 2, false])
  assert.deepEqual(calls.map(({ project, page, page_size }) => [project, page, page_size]), [[1, 1, 20], [2, 1, 20], [2, 2, 20], [2, 2, 20]])
})

test('ScriptList ignores a late history response and rechecks the frozen row after confirmation', async t => {
  const historyA = deferred()
  const confirm = deferred()
  const rollbacks = []
  const list = await loadSfcSetup('src/views/ui-automation/scripts/ScriptList.vue', {
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/api/ui_automation': scriptListApi({
      getTestScriptRevisions: async id => id === 1 ? historyA.promise : { data: { results: [{ id: 202, script_id: 2, previous_revision: 3 }] } },
      rollbackTestScript: async (...args) => { rollbacks.push(args); return { data: { revision: 5 } } },
    }),
    '@/utils/script-download.mjs': { downloadScriptFile() {} },
  }, { confirm: () => confirm.promise })
  t.after(list.dispose)
  const state = list.state
  state.selectedProject.value = 7
  state.scripts.value = [
    { id: 1, project: { id: 7 }, name: 'A', revision: 3 },
    { id: 2, project: { id: 7 }, name: 'B', revision: 4 },
  ]
  const oldHistory = state.openRevisionHistory({ id: 1, project: { id: 7 }, name: 'A', revision: 3 })
  await state.openRevisionHistory({ id: 2, project: { id: 7 }, name: 'B', revision: 4 })
  historyA.resolve({ data: { results: [{ id: 101, script_id: 1, previous_revision: 2 }] } })
  await oldHistory
  assert.deepEqual([state.historyScript.value.id, state.scriptRevisions.value[0].id], [2, 202])

  const pendingRollback = state.rollbackToRevision(state.scriptRevisions.value[0])
  await state.openRevisionHistory({ id: 1, project: { id: 7 }, name: 'A', revision: 3 })
  confirm.resolve(true)
  await pendingRollback
  assert.deepEqual(plain(rollbacks), [])
  assert.equal(state.historyScript.value.id, 1)
})

test('PageObjectManager isolates project lists and selected-object details and recovers failed requests', async t => {
  const staleObjects = deferred()
  const staleAvailable = deferred()
  const detailA = deferred()
  let failDetailB = true
  const manager = await setup(t, 'page-objects/PageObjectManager', {
    getPageObjects: async ({ project }) => project === 1 ? staleObjects.promise : { data: [
      { id: 20, project: 2 }, { id: 1, project: 2 }, { id: 2, project: 2 },
    ] },
    getElements: async ({ project }) => project === 1 ? staleAvailable.promise : { data: [{ id: 202, project: 2 }] },
    getPageObjectElements: async id => {
      if (id === 1) return detailA.promise
      if (failDetailB) throw new Error('details unavailable')
      return { data: [{ id: 220, element: { id: 202 } }] }
    },
  })
  manager.projectId.value = 1
  const oldProject = manager.onProjectChange()
  manager.projectId.value = 2
  await manager.onProjectChange()
  staleObjects.resolve({ data: [{ id: 10, project: 1 }] })
  staleAvailable.resolve({ data: [{ id: 101, project: 1 }] })
  await oldProject
  assert.deepEqual([manager.pageObjects.value[0].id, manager.availableElements.value[0].id], [20, 202])

  const requestA = manager.selectPageObject({ id: 1, project: 2 })
  await manager.selectPageObject({ id: 2, project: 2 })
  assert.deepEqual([manager.pageObjectElementsError.value, manager.pageObjectElements.value.length], [true, 0])
  detailA.resolve({ data: [{ id: 110 }] })
  await requestA
  assert.equal(manager.selectedPageObject.value.id, 2)
  failDetailB = false
  await manager.selectPageObject({ id: 2, project: 2 })
  assert.deepEqual([manager.pageObjectElementsError.value, manager.pageObjectElements.value[0].id], [false, 220])
})

test('PageObjectManager pages every available element and can add the twenty-first option', async t => {
  const calls = []
  const additions = []
  const rows = Array.from({ length: 21 }, (_, index) => ({ id: index + 1, project: 7, name: `Element ${index + 1}` }))
  const manager = await setup(t, 'page-objects/PageObjectManager', {
    getElements: async params => {
      calls.push({ ...params })
      const start = (params.page - 1) * 20
      return { data: { count: 21, next: start + 20 < 21 ? '?page=2' : null, results: rows.slice(start, start + 20) } }
    },
    getPageObjectElements: async () => ({ data: [] }),
    createPageObjectElement: async data => { additions.push(plain(data)); return { data: {} } },
  })
  manager.projectId.value = 7
  manager.pageObjects.value = [{ id: 31, project: 7 }]
  await manager.loadAvailableElements()
  await manager.selectPageObject({ id: 31, project: 7 })
  manager.addElementFormRef.value = { validate: async () => true }
  Object.assign(manager.addElementForm, { element_id: 21, method_name: 'element21' })
  await manager.handleAddElement()

  assert.deepEqual(calls.map(call => [call.project, call.page, call.page_size]), [[7, 1, 100], [7, 2, 100]])
  assert.deepEqual([manager.availableElements.value.length, manager.availableElements.value.at(-1).id], [21, 21])
  assert.deepEqual(additions, [{ page_object_id: 31, element_id: 21, method_name: 'element21', is_property: true, order: 0 }])
})

test('ElementList ignores late list, detail, and locator-impact responses and lets current failures retry', async t => {
  const staleList = deferred()
  const staleDetail = deferred()
  const staleImpact = deferred()
  let failList = false
  let failImpactB = true
  const deletions = []
  const page = await setup(t, 'elements/ElementList', {
    getElements: async params => {
      if (params.project === 1) return staleList.promise
      if (failList) throw new Error('current list unavailable')
      return { data: { count: 1, results: [{ id: 2, project_id: 2, page: 'B' }] } }
    },
    getElementDetail: async id => id === 1 ? staleDetail.promise : { data: { id: 2, project_id: 2, name: 'B' } },
    getElementImpact: async id => {
      if (id === 1) return staleImpact.promise
      if (failImpactB) throw new Error('current impact unavailable')
      return { data: { element_id: 2, project_id: 2, page_objects: [], scripts: [], test_cases: [], test_suites: [], coverage: { blind_spots: [] } } }
    },
    deleteElement: async id => { deletions.push(id); return { data: {} } },
  })
  page.projectId.value = 1
  const oldList = page.loadElements()
  page.projectId.value = 2
  await page.onProjectChange()
  staleList.resolve({ data: { count: 1, results: [{ id: 1, project_id: 1 }] } })
  await oldList
  assert.deepEqual([page.elements.value[0].id, page.total.value], [2, 1])
  await page.handleDeleteElement({ id: 1, project_id: 1 })
  assert.deepEqual(deletions, [])

  failList = true
  await page.loadElements()
  assert.deepEqual([page.elements.value.length, page.elementsLoadError.value], [0, true])
  failList = false
  await page.loadElements()
  assert.deepEqual([page.elements.value[0].id, page.elementsLoadError.value], [2, false])

  page.elements.value = [{ id: 1, project_id: 2 }, { id: 2, project_id: 2 }]
  const oldDetail = page.showElementDetail({ id: 1, project_id: 2 })
  await page.showElementDetail({ id: 2, project_id: 2 })
  staleDetail.resolve({ data: { id: 1, project_id: 2 } })
  await oldDetail
  assert.equal(page.currentElementDetail.value.id, 2)

  const oldImpact = page.showLocatorImpact({ id: 1, project_id: 2 })
  await page.showLocatorImpact({ id: 2, project_id: 2 })
  assert.equal(page.impactError.value, true)
  staleImpact.resolve({ data: { element_id: 1, project_id: 2 } })
  await oldImpact
  assert.equal(page.locatorImpact.value, null)
  failImpactB = false
  await page.retryLocatorImpact()
  assert.deepEqual([page.locatorImpact.value.element_id, page.impactError.value], [2, false])
  await page.handleDeleteElement(page.elements.value[1])
  assert.deepEqual(deletions, [2])
})
