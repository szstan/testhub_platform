import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { nextTick, reactive } from 'vue'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const instances = []
afterEach(() => instances.splice(0).forEach(instance => instance.dispose()))

const icons = Object.fromEntries(['Upload', 'Download', 'FolderAdd', 'DocumentCopy', 'Check', 'Search', 'Link', 'Refresh', 'Camera'].map(name => [name, {}]))
const appApi = overrides => ({
  getComponents: async () => ({ data: [{ type: 'tap', schema: { properties: {}, required: [] }, default_config: {} }] }),
  getCustomComponents: async () => ({ data: [] }),
  createCustomComponent: async () => ({}),
  updateCustomComponent: async () => ({}),
  deleteCustomComponent: async () => ({}),
  importComponentPackage: async () => ({}),
  exportComponentPackage: async () => ({}),
  getTestCaseDetail: async () => ({ data: {} }),
  createTestCase: async () => ({}),
  updateTestCase: async () => ({}),
  getAppElementList: async () => ({ data: { results: [] } }),
  getAppImageCategories: async () => ({ data: [] }),
  getAppDevice: async () => ({ data: {} }),
  acquireRecorderLease: async () => ({}),
  releaseRecorderLease: async () => ({}),
  heartbeatDevice: async () => ({}),
  captureDeviceScreenshot: async () => ({}),
  recordDeviceInteraction: async () => ({}),
  getAppProjects: async () => ({ data: { results: [] } }),
  getPackageList: async () => ({ data: { results: [] } }),
  ...overrides,
})

const createSceneBuilder = async ({ api = {}, store = reactive({ user: { id: 7 }, sessionGeneration: 1 }) } = {}) => {
  const instance = await loadSfcSetup('src/views/app-automation/test-cases/SceneBuilder.vue', {
    'vue-router': { useRoute: () => ({ query: {} }) },
    '@element-plus/icons-vue': icons,
    vuedraggable: { default: {} },
    '../elements/components/CaptureElementDialog.vue': { default: {} },
    '../components/DeviceRecorder.vue': { default: {} },
    '../components/NativeElementInspector.vue': { default: {} },
    '../components/StepDiagnostics.vue': { default: {} },
    '../components/SceneDataPanel.vue': { default: {} },
    './NestedFlowEditor.vue': { default: {} },
    '@/stores/user': { useUserStore: () => ({
      user: store.user,
      accessToken: 'test-token',
      getSessionGeneration: () => store.sessionGeneration,
    }) },
    '@/api/app-automation': appApi(api),
    '@/api/app-device-options': { getAllAppDevices: async () => [] },
  })
  instances.push(instance)
  return { instance, store }
}

const rows = (count, makeRow) => Array.from({ length: count }, (_, index) => makeRow(index + 1))
const page = (items, count, next) => ({ data: { count, next, results: items } })
const flush = async () => {
  await Promise.resolve()
  await new Promise(resolve => setImmediate(resolve))
}

test('SceneBuilder loads later project pages so a persisted Appium project remains selectable', async () => {
  const projectRequests = []
  const projects = rows(101, id => ({ id, name: `Project ${id}`, appium_enabled: id === 101 }))
  const { instance } = await createSceneBuilder({ api: {
    getAppProjects: async params => {
      projectRequests.push(plain(params))
      const pageNumber = params.page || 1
      return page(projects.slice((pageNumber - 1) * 100, pageNumber * 100), 101, pageNumber === 1 ? '?page=2' : null)
    },
  } })

  await instance.state.loadProjectList()
  instance.state.sceneForm.value.project = 101

  assert.deepEqual(projectRequests.map(request => request.page), [1, 2])
  assert.equal(instance.state.projectList.value.length, 101)
  assert.equal(instance.state.selectedSceneProject.value?.id, 101)
  assert.equal(instance.state.sceneProjectAppiumEnabled.value, true)
  assert.equal(instance.state.projectListStatus.value, 'loaded')
})

test('SceneBuilder loads later package pages so a persisted Appium package remains available', async () => {
  const packageRequests = []
  const packages = rows(101, id => ({ id, package_name: `com.example.app${id}` }))
  const { instance } = await createSceneBuilder({ api: {
    getPackageList: async params => {
      packageRequests.push(plain(params))
      const pageNumber = params.page || 1
      return page(packages.slice((pageNumber - 1) * 100, pageNumber * 100), 101, pageNumber === 1 ? '?page=2' : null)
    },
  } })

  await instance.state.loadScenePackageList()
  instance.state.sceneForm.value.app_package = 101

  assert.deepEqual(packageRequests.map(request => request.page), [1, 2])
  assert.equal(instance.state.appPackageList.value.length, 101)
  assert.equal(instance.state.appPackageList.value.some(item => String(item.id) === '101'), true)
  assert.equal(instance.state.packageListStatus.value, 'loaded')
})

test('SceneBuilder saves later-page Appium project and package IDs through create and update', async () => {
  const projectRequests = []
  const packageRequests = []
  const writes = []
  const projects = rows(101, id => ({ id, name: `Project ${id}`, appium_enabled: id === 101 }))
  const packages = rows(101, id => ({ id, package_name: `com.example.app${id}` }))
  const { instance } = await createSceneBuilder({ api: {
    getAppProjects: async params => {
      projectRequests.push(plain(params))
      const pageNumber = params.page || 1
      return page(projects.slice((pageNumber - 1) * 100, pageNumber * 100), 101, pageNumber === 1 ? '?page=2' : null)
    },
    getPackageList: async params => {
      packageRequests.push(plain(params))
      const pageNumber = params.page || 1
      return page(packages.slice((pageNumber - 1) * 100, pageNumber * 100), 101, pageNumber === 1 ? '?page=2' : null)
    },
    createTestCase: async payload => {
      writes.push({ action: 'create', payload: plain(payload) })
      return { data: { id: 501 } }
    },
    updateTestCase: async (id, payload) => {
      writes.push({ action: 'update', id, payload: plain(payload) })
      return { data: { id } }
    },
  } })

  await instance.state.loadProjectList()
  await instance.state.loadScenePackageList()
  Object.assign(instance.state.sceneForm.value, {
    name: 'Late-page Appium case', engine: 'appium', project: 101, app_package: 101,
  })
  instance.state.editorInitializationStatus.value = 'ready'
  instance.state.caseDetailStatus.value = 'not-required'
  instance.state.componentDefinitionsStatus.value = 'loaded'
  instance.state.customComponentDefinitionsStatus.value = 'loaded'
  instance.state.componentDefinitions.value = {
    tap: { type: 'tap', schema: { properties: {}, required: [] }, default_config: {} },
  }
  instance.state.scenarioSteps.value = [{ id: 'step-1', type: 'tap', config: {} }]

  assert.deepEqual(projectRequests.map(request => request.page), [1, 2])
  assert.deepEqual(packageRequests.map(request => request.page), [1, 2])
  assert.equal(instance.state.selectedSceneProject.value?.id, 101)
  assert.equal(instance.state.sceneProjectAppiumEnabled.value, true)
  assert.equal(instance.state.appPackageList.value.some(item => item.id === 101), true)

  await instance.state.saveScene()
  instance.state.sceneForm.value.name = 'Updated late-page Appium case'
  await instance.state.saveScene()

  assert.deepEqual(writes.map(({ action, id }) => ({ action, id })), [
    { action: 'create', id: undefined },
    { action: 'update', id: 501 },
  ])
  for (const { payload } of writes) {
    assert.deepEqual({ project: payload.project, app_package: payload.app_package, engine: payload.engine }, {
      project: 101, app_package: 101, engine: 'appium',
    })
  }
})

test('SceneBuilder reloads option pages on account change and ignores the previous account response', async () => {
  const requests = [deferred(), deferred()]
  let requestIndex = 0
  const { instance, store } = await createSceneBuilder({ api: {
    getAppProjects: () => requests[requestIndex++].promise,
  } })

  const oldAccountLoad = instance.state.loadProjectList()
  store.sessionGeneration += 1
  await nextTick()
  assert.equal(requestIndex, 2)

  requests[1].resolve(page([{ id: 202, name: 'Current account project', appium_enabled: true }], 1, null))
  await flush()
  requests[0].resolve(page([{ id: 101, name: 'Previous account project', appium_enabled: true }], 1, null))
  await oldAccountLoad

  assert.deepEqual(plain(instance.state.projectList.value).map(project => project.id), [202])
  assert.equal(instance.state.projectListStatus.value, 'loaded')
})

test('SceneBuilder ignores project responses that finish after unmount', async () => {
  const request = deferred()
  const { instance } = await createSceneBuilder({ api: { getAppProjects: () => request.promise } })
  const load = instance.state.loadProjectList()

  instance.dispose()
  request.resolve(page([{ id: 101, name: 'Late project' }], 1, null))
  await load

  assert.deepEqual(plain(instance.state.projectList.value), [])
  assert.equal(instance.state.projectListStatus.value, 'loading')
})

const createExecutionList = async (route, getExecutionList, store = reactive({
  user: { id: 7 }, accessToken: 'test-token', sessionGeneration: 1,
}), getAppProjects = async () => ({ data: { results: [] } })) => {
  const instance = await loadSfcSetup('src/views/app-automation/executions/ExecutionList.vue', {
    'vue-router': { useRouter: () => ({ push() {} }), useRoute: () => route },
    '@element-plus/icons-vue': { Search: {}, Refresh: {} },
    '@/api/app-automation': {
      getExecutionList,
      getExecutionDetail: async () => ({ data: {} }),
      stopExecution: async () => ({ data: { success: true } }),
      getAppProjects,
    },
    '@/api/app-step-diagnostics': { getFlowFailureScreenshot: async () => ({ data: new Blob() }) },
    '@/utils/app-automation-report.mjs': { openAppExecutionReport: async () => ({ opened: true }) },
    '@/utils/app-automation-helpers': {
      getExecutionStatusType: () => 'info', getExecutionStatusText: value => value,
      getDisplayStatus: () => ({ type: 'info', text: '' }), formatDateTime: value => value,
    },
    '@/stores/user': { useUserStore: () => ({
      get user() { return store.user },
      get accessToken() { return store.accessToken },
      getSessionGeneration: () => store.sessionGeneration,
    }) },
  }, { setInterval: () => 1, clearInterval() {} })
  instances.push(instance)
  await instance.mount()
  return instance
}

test('APP execution list clears old project options, reloads for the new account, and ignores replies after unmount', async () => {
  const store = reactive({ user: { id: 7 }, accessToken: 'old-token', sessionGeneration: 1 })
  const route = reactive({ query: {} })
  const previousAccountRefresh = deferred()
  const currentAccountReply = deferred()
  const postUnmountReply = deferred()
  const pendingReplies = [previousAccountRefresh, currentAccountReply, postUnmountReply]
  let projectRequestIndex = 0
  const instance = await createExecutionList(route, async () => ({ data: { results: [], count: 0 } }), store, () => {
    const requestIndex = projectRequestIndex++
    if (requestIndex === 0) return Promise.resolve({ data: { results: [{ id: 71, name: 'Previous account project' }] } })
    const reply = pendingReplies[requestIndex - 1]
    assert.ok(reply, 'unexpected project-list request')
    return reply.promise
  })
  await flush()
  assert.equal(projectRequestIndex, 1)
  assert.deepEqual(instance.state.projectList.value.map(project => project.id), [71])

  instance.state.projectFilter.value = 71
  instance.state.currentPage.value = 4
  instance.state.pageSize.value = 50
  const staleOldAccountLoad = instance.state.loadProjectOptions()
  assert.equal(projectRequestIndex, 2)

  store.user = { id: 8 }
  store.accessToken = 'new-token'
  store.sessionGeneration += 1
  await nextTick()

  assert.equal(projectRequestIndex, 3)
  assert.deepEqual(plain(instance.state.projectList.value), [])
  assert.equal(instance.state.projectFilter.value, null)
  assert.equal(instance.state.currentPage.value, 1)

  previousAccountRefresh.resolve({ data: { results: [{ id: 72, name: 'Late previous account project' }] } })
  await staleOldAccountLoad
  assert.deepEqual(plain(instance.state.projectList.value), [])

  currentAccountReply.resolve({ data: { results: [{ id: 81, name: 'Current account project' }] } })
  await flush()
  assert.deepEqual(instance.state.projectList.value.map(project => project.id), [81])

  const postUnmountLoad = instance.state.loadProjectOptions()
  instance.dispose()
  postUnmountReply.resolve({ data: { results: [{ id: 82, name: 'Late unmounted project' }] } })
  await postUnmountLoad

  assert.deepEqual(instance.state.projectList.value.map(project => project.id), [81])
  assert.equal(instance.state.projectFilter.value, null)
})

test('APP execution list keeps rows, count, and loading in the current route scope during reverse replies', async () => {
  const route = reactive({ query: { execution_ids: '1' } })
  const requests = []
  const instance = await createExecutionList(route, params => {
    const request = deferred()
    requests.push({ params: plain(params), request })
    return request.promise
  })
  assert.equal(requests.length, 1)

  route.query.execution_ids = '2'
  await nextTick()
  assert.equal(requests.length, 2)
  assert.equal(instance.state.loading.value, true)

  requests[0].request.resolve({ data: { results: [{ id: 1 }], count: 1 } })
  await flush()
  assert.deepEqual(plain(instance.state.executions.value), [])
  assert.equal(instance.state.total.value, 0)
  assert.equal(instance.state.loading.value, true)

  requests[1].request.resolve({ data: { results: [{ id: 2 }], count: 9 } })
  await flush()
  assert.deepEqual(instance.state.executions.value.map(item => item.id), [2])
  assert.equal(instance.state.total.value, 9)
  assert.equal(instance.state.loading.value, false)
  assert.deepEqual(requests.map(item => item.params.id__in), ['1', '2'])
})

test('APP execution list suppresses a late error from an obsolete execution_ids scope', async () => {
  const route = reactive({ query: { execution_ids: '1' } })
  const requests = []
  const instance = await createExecutionList(route, params => {
    const request = deferred()
    requests.push(request)
    return request.promise
  })

  route.query.execution_ids = '2'
  await nextTick()
  requests[0].reject(new Error('obsolete request failed'))
  await flush()

  assert.equal(instance.messages.some(message => message.type === 'error'), false)
  assert.equal(instance.state.loading.value, true)

  requests[1].resolve({ data: { results: [{ id: 2 }], count: 1 } })
  await flush()
  assert.deepEqual(instance.state.executions.value.map(item => item.id), [2])
  assert.equal(instance.messages.some(message => message.type === 'error'), false)
})

test('APP execution list reloads for the current account and ignores the previous account reply', async () => {
  const store = reactive({ user: { id: 7 }, accessToken: 'old-token', sessionGeneration: 1 })
  const route = reactive({ query: { execution_ids: '1' } })
  const requests = []
  const instance = await createExecutionList(route, () => {
    const request = deferred()
    requests.push(request)
    return request.promise
  }, store)
  assert.equal(requests.length, 1)

  store.user = { id: 8 }
  store.accessToken = 'new-token'
  store.sessionGeneration += 1
  await nextTick()
  assert.equal(requests.length, 2)
  assert.equal(instance.state.loading.value, true)

  requests[1].resolve({ data: { results: [{ id: 81 }], count: 3 } })
  await flush()
  requests[0].resolve({ data: { results: [{ id: 71 }], count: 5 } })
  await flush()

  assert.deepEqual(instance.state.executions.value.map(item => item.id), [81])
  assert.equal(instance.state.total.value, 3)
  assert.equal(instance.state.loading.value, false)
})

test('APP execution list invalidates pending rows and loading when unmounted', async () => {
  const request = deferred()
  const route = reactive({ query: { execution_ids: '1' } })
  const instance = await createExecutionList(route, () => request.promise)
  assert.equal(instance.state.loading.value, true)

  instance.dispose()
  request.resolve({ data: { results: [{ id: 1 }], count: 1 } })
  await flush()

  assert.deepEqual(plain(instance.state.executions.value), [])
  assert.equal(instance.state.total.value, 0)
  assert.equal(instance.state.loading.value, false)
})
