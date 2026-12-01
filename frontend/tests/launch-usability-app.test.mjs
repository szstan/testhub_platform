import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, test } from 'node:test'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const instances = []
const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
afterEach(() => instances.splice(0).forEach(instance => instance.dispose()))

const projectApi = overrides => ({
  getAppProjects: async () => ({ data: { results: [] } }),
  createAppProject: async () => ({}),
  updateAppProject: async () => ({}),
  deleteAppProject: async () => ({}),
  ...overrides,
})

test('APP projects expose Appium opt-in across create, edit, and detail without implying device readiness', async () => {
  const writes = []
  const instance = await loadSfcSetup('src/views/app-automation/projects/ProjectList.vue', {
    '@element-plus/icons-vue': { Plus: {}, Search: {} },
    '@/api/app-automation.js': projectApi({
      createAppProject: async data => writes.push(['create', plain(data)]),
      updateAppProject: async (id, data) => writes.push(['update', id, plain(data)]),
    }),
  })
  instances.push(instance)

  const project = { id: 8, name: 'Native app', status: 'IN_PROGRESS', appium_enabled: true }
  instance.state.openEditDialog(project)
  assert.equal(instance.state.form.appium_enabled, true)
  instance.state.viewDetail(project)
  assert.equal(instance.state.selectedProject.value.appium_enabled, true)

  instance.state.formRef.value = { validate: async () => true }
  await instance.state.handleSubmit()
  assert.equal(writes[0][0], 'update')
  assert.equal(writes[0][2].appium_enabled, true)

  instance.state.openCreateDialog()
  instance.state.form.name = 'New native app'
  instance.state.form.appium_enabled = true
  await instance.state.handleSubmit()
  assert.equal(writes[1][0], 'create')
  assert.equal(writes[1][1].appium_enabled, true)

  const source = await readFile(resolve(frontend, 'src/views/app-automation/projects/ProjectList.vue'), 'utf8')
  assert.match(source, /v-model="form\.appium_enabled"/)
  assert.match(source, /selectedProject\.appium_enabled/)
  assert.match(source, /appium.*(device|ready|readiness)|(?:device|ready|readiness).*appium/is)
})

test('SceneBuilder distinguishes prerequisite load states and blocks Appium use when device readiness is unknown', async () => {
  const projectResponses = [new Error('project API unavailable'), { data: { results: [] } }, { data: { results: [{ id: 8, name: 'Native project', appium_enabled: true }] } }]
  const packageResponses = [new Error('package API unavailable'), { data: [] }, { data: { results: [{ id: 3, package_name: 'com.example.app' }] } }]
  const deviceResponses = [new Error('device API unavailable'), [], [{ id: 11, device_id: 'offline-stub', status: 'online' }]]
  const nextResponse = async responses => {
    const response = responses.shift()
    if (response instanceof Error) throw response
    return response
  }
  const caseWrites = []
  const api = {
    getComponents: async () => ({ data: [{ type: 'tap', schema: { properties: { selector: { type: 'string' } }, required: ['selector'] }, default_config: {} }] }),
    getCustomComponents: async () => ({ data: [] }),
    createCustomComponent: async () => ({}), updateCustomComponent: async () => ({}), deleteCustomComponent: async () => ({}),
    importComponentPackage: async () => ({}), exportComponentPackage: async () => ({}),
    getTestCaseDetail: async () => ({ data: {} }), createTestCase: async data => { caseWrites.push(data); return { data: { id: 1 } } }, updateTestCase: async () => ({}),
    getAppElementList: async () => ({ data: { results: [] } }), getAppImageCategories: async () => ({ data: [] }),
    getAppDevice: async () => ({ data: {} }), acquireRecorderLease: async () => ({}), releaseRecorderLease: async () => ({}),
    heartbeatDevice: async () => ({}), captureDeviceScreenshot: async () => ({}), recordDeviceInteraction: async () => ({}),
    getAppProjects: async () => nextResponse(projectResponses),
    getPackageList: async () => nextResponse(packageResponses),
  }
  const instance = await loadSfcSetup('src/views/app-automation/test-cases/SceneBuilder.vue', {
    'vue-router': { useRoute: () => ({ query: {} }) },
    '@element-plus/icons-vue': Object.fromEntries(['Upload', 'Download', 'FolderAdd', 'DocumentCopy', 'Check', 'Search', 'Link', 'Refresh', 'Camera'].map(name => [name, {}])),
    vuedraggable: { default: {} },
    '../elements/components/CaptureElementDialog.vue': { default: {} },
    '../components/DeviceRecorder.vue': { default: {} },
    '../components/NativeElementInspector.vue': { default: {} },
    '../components/StepDiagnostics.vue': { default: {} },
    '../components/SceneDataPanel.vue': { default: {} },
    './NestedFlowEditor.vue': { default: {} },
    '@/stores/user': { useUserStore: () => ({ user: { id: 7 }, accessToken: 'test', getSessionGeneration: () => 1 }) },
    '@/api/app-automation': api,
    '@/api/app-device-options': { getAllAppDevices: async () => nextResponse(deviceResponses) },
  })
  instances.push(instance)
  await instance.mount()
  await new Promise(resolve => setImmediate(resolve))

  assert.equal(instance.state.projectListStatus.value, 'failed')
  assert.equal(instance.state.packageListStatus.value, 'failed')
  assert.equal(instance.state.recorderDevicesStatus.value, 'failed')
  assert.equal(instance.state.projectListMessageKey.value, 'appAutomation.sceneBuilder.projectLoadFailed')
  assert.equal(instance.state.packageListMessageKey.value, 'appAutomation.sceneBuilder.packageLoadFailed')
  assert.equal(instance.state.recorderDevicesMessageKey.value, 'appAutomation.sceneBuilder.deviceLoadFailed')

  instance.state.recorderDevices.value = [{ id: 11, device_id: 'offline-stub', status: 'online' }]
  instance.state.recorderDeviceId.value = 11
  instance.state.recorderDevicesStatus.value = 'loading'
  assert.equal(instance.state.canStartRecorder.value, false)

  instance.state.sceneForm.value = { name: 'Native case', description: '', project: 8, app_package: 3, engine: 'appium' }
  instance.state.scenarioSteps.value = [{ id: 'step-1', type: 'tap', config: { selector: 'Continue' } }]
  instance.state.editorInitializationStatus.value = 'ready'
  instance.state.componentDefinitionsStatus.value = 'loaded'
  instance.state.customComponentDefinitionsStatus.value = 'loaded'
  await instance.state.saveScene()
  assert.equal(caseWrites.length, 0)
  assert.equal(instance.messages.some(message => /project.*(load|unavailable)|prerequisite/i.test(message.text)), true)

  await instance.state.loadProjectList()
  assert.equal(instance.state.projectListStatus.value, 'empty')
  await instance.state.loadProjectList()
  assert.equal(instance.state.projectListStatus.value, 'loaded')
  await instance.state.loadScenePackageList()
  assert.equal(instance.state.packageListStatus.value, 'empty')
  await instance.state.loadScenePackageList()
  assert.equal(instance.state.packageListStatus.value, 'loaded')
  await instance.state.loadRecorderDevices()
  assert.equal(instance.state.recorderDevicesStatus.value, 'empty')
  await instance.state.loadRecorderDevices()
  instance.state.recorderDeviceId.value = 11
  assert.equal(instance.state.recorderDevicesStatus.value, 'loaded')
  assert.equal(instance.state.canStartRecorder.value, true)

  const source = await readFile(resolve(frontend, 'src/views/app-automation/test-cases/SceneBuilder.vue'), 'utf8')
  assert.match(source, /projectListStatus/)
  assert.match(source, /packageListStatus/)
  assert.match(source, /recorderDevicesStatus/)
  assert.match(source, /@click="loadProjectList"/)
  assert.match(source, /@click="loadScenePackageList"/)
})

test('suite submission links accepted execution IDs to the live APP execution view', async () => {
  const navigations = []
  const device = { id: 11, device_id: 'offline-stub', name: 'Stub', status: 'online', locked_by: null }
  const instance = await loadSfcSetup('src/views/app-automation/suites/SuiteList.vue', {
    '@element-plus/icons-vue': Object.fromEntries(['Plus', 'Refresh', 'Search', 'Check', 'Close', 'Rank'].map(name => [name, {}])),
    vuedraggable: { default: {} },
    '@/api/app-automation': {
      getTestSuiteList: async () => ({ data: { results: [] } }), getTestSuiteDetail: async () => ({ data: {} }),
      createTestSuite: async () => ({}), updateTestSuite: async () => ({}), deleteTestSuite: async () => ({}),
      addTestCasesToSuite: async () => ({}), removeTestCaseFromSuite: async () => ({}), updateSuiteTestCaseOrder: async () => ({}),
      runTestSuite: async () => ({ data: { success: true, data: { execution_ids: [51, 52] }, device } }),
      getTestSuiteExecutions: async () => ({ data: { data: [] } }), getExecutionDetail: async () => ({ data: {} }),
      getPackageList: async () => ({ data: { results: [] } }), getAppProjects: async () => ({ data: { results: [] } }),
      getAppDevice: async () => ({ data: device }),
    },
    '@/api/app-device-options': { getAllAppDevices: async () => [device] },
    '@/api/app-test-case-options': { getAllAppTestCases: async () => [] },
    '@/utils/app-automation-helpers': { getExecutionStatusType: () => 'info', getExecutionStatusText: value => value, getDisplayStatus: () => ({ type: 'info', text: '' }), formatDateTime: value => value },
    '@/utils/app-automation-report.mjs': { openAppExecutionReport: async () => ({ opened: true }) },
    '@/utils/app-automation-device-execution.mjs': {
      canSelectAppExecutionDevice: () => true, getAppExecutionErrorMessage: error => error.message,
      normalizeAppDevice: value => value, normalizeAppDeviceList: value => value,
      prepareAppDeviceForExecution: async () => device,
    },
    '@/stores/user': { useUserStore: () => ({ user: { id: 7 }, getSessionGeneration: () => 1 }) },
    'vue-router': { useRouter: () => ({ push: value => navigations.push(value) }) },
  })
  instances.push(instance)

  instance.state.runConfig.value.deviceId = 11
  await instance.state.runSuite({ id: 4, name: 'Native suite', test_case_count: 2 })
  assert.deepEqual(plain(navigations), [{ name: 'AppExecutionList', query: { execution_ids: '51,52' } }])
})

test('live execution context and report queries use real terminal statuses and accepted IDs', async () => {
  const executionCalls = []
  const executionRoute = { query: { execution_ids: '51,52' } }
  const executionList = await loadSfcSetup('src/views/app-automation/executions/ExecutionList.vue', {
    'vue-router': { useRouter: () => ({ push() {} }), useRoute: () => executionRoute },
    '@element-plus/icons-vue': { Search: {}, Refresh: {} },
    '@/api/app-automation': {
      getExecutionList: async params => { executionCalls.push(plain(params)); return { data: { results: [], count: 0 } } },
      getExecutionDetail: async () => ({ data: {} }), stopExecution: async () => ({ data: { success: true } }),
      getAppProjects: async () => ({ data: { results: [] } }),
    },
    '@/api/app-step-diagnostics': { getFlowFailureScreenshot: async () => ({ data: new Blob() }) },
    '@/utils/app-automation-report.mjs': { openAppExecutionReport: async () => ({ opened: true }) },
    '@/utils/app-automation-helpers': { getExecutionStatusType: () => 'info', getExecutionStatusText: value => value, getDisplayStatus: () => ({ type: 'info', text: '' }), formatDateTime: value => value },
    '@/stores/user': { useUserStore: () => ({ user: { id: 7 }, getSessionGeneration: () => 1 }) },
  }, { setInterval: () => 1, clearInterval() {} })
  instances.push(executionList)
  await executionList.mount()
  assert.equal(executionCalls[0].id__in, '51,52')

  const suiteCalls = []
  const caseCalls = []
  const reportList = await loadSfcSetup('src/views/app-automation/reports/ReportList.vue', {
    '@element-plus/icons-vue': { Search: {}, DataAnalysis: {} },
    '@/api/app-automation.js': {
      getExecutionList: async params => { caseCalls.push(plain(params)); return { data: { results: [], count: 0 } } },
      getExecutionDetail: async () => ({ data: {} }), deleteExecution: async () => ({}),
      getTestSuiteList: async params => { suiteCalls.push(plain(params)); return { data: { results: [], count: 0 } } },
      getTestSuiteExecutions: async () => ({ data: { data: [] } }),
      getAppProjects: async () => ({ data: { results: [] } }),
    },
    '@/utils/app-automation-helpers.js': { getExecutionStatusType: () => 'info', getExecutionStatusText: value => value, getDisplayStatus: () => ({ type: 'info', text: '' }), formatDateTime: value => value },
    '@/utils/app-automation-report.mjs': { openAppExecutionReport: async () => ({ opened: true }) },
  })
  instances.push(reportList)
  await reportList.mount()
  await reportList.state.loadCaseReports()

  assert.equal(suiteCalls[0].execution_status__in, 'completed,error,success,failed')
  assert.equal(caseCalls.at(-1).status__in, 'completed,error,stopped,success,failed')
  assert.equal(caseCalls.at(-1).status__in.includes('pending'), false)

  reportList.state.suiteStatusFilter.value = 'completed'
  await reportList.state.loadSuiteReports()
  assert.equal(suiteCalls.at(-1).execution_status, 'completed')
  reportList.state.suiteStatusFilter.value = 'outcome:passed'
  await reportList.state.loadSuiteReports()
  assert.equal(suiteCalls.at(-1).execution_result, 'passed')
  assert.equal('execution_status' in suiteCalls.at(-1), false)
  reportList.state.suiteStatusFilter.value = 'outcome:failed'
  await reportList.state.loadSuiteReports()
  assert.equal(suiteCalls.at(-1).execution_result, 'failed')
  assert.equal('execution_status' in suiteCalls.at(-1), false)
  reportList.state.suiteStatusFilter.value = 'error'
  await reportList.state.loadSuiteReports()
  assert.equal(suiteCalls.at(-1).execution_status, 'error')

  reportList.state.caseStatusFilter.value = 'completed'
  await reportList.state.loadCaseReports()
  assert.equal(caseCalls.at(-1).status, 'completed')
  reportList.state.caseStatusFilter.value = 'outcome:passed'
  await reportList.state.loadCaseReports()
  assert.equal(caseCalls.at(-1).result, 'passed')
  assert.equal('status' in caseCalls.at(-1), false)
  reportList.state.caseStatusFilter.value = 'outcome:failed'
  await reportList.state.loadCaseReports()
  assert.equal(caseCalls.at(-1).result, 'failed')
  assert.equal('status' in caseCalls.at(-1), false)
  reportList.state.caseStatusFilter.value = 'stopped'
  await reportList.state.loadCaseReports()
  assert.equal(caseCalls.at(-1).status, 'stopped')
  assert.equal('status__in' in caseCalls.at(-1), false)
  reportList.state.caseStatusFilter.value = 'all'
  await reportList.state.loadCaseReports()
  assert.equal('status' in caseCalls.at(-1), false)
  assert.equal('status__in' in caseCalls.at(-1), false)

  const reportSource = await readFile(resolve(frontend, 'src/views/app-automation/reports/ReportList.vue'), 'utf8')
  assert.equal((reportSource.match(/value="outcome:passed"/g) || []).length, 2)
  assert.equal((reportSource.match(/value="outcome:failed"/g) || []).length, 2)
})
