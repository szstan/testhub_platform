import assert from 'node:assert/strict'
import test from 'node:test'
import { ref } from 'vue'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'
import * as workflows from '../src/utils/execution-workflows.mjs'

const turn = () => new Promise(resolve => setImmediate(resolve))
const suiteResponse = { data: {
  id: 9, name: 'Suite draft', project: { id: 10 },
  suite_cases: [{ testcase_id: 8 }],
} }

async function planPage(t, get) {
  const router = { currentRoute: ref({ query: { suite_id: '9' } }), push() {} }
  const h = await loadSfcSetup('src/views/executions/ExecutionListView.vue', {
    '@/utils/api': { default: { get } },
    '@/utils/execution-workflows.mjs': workflows,
    'vue-router': { useRouter: () => router },
    '@element-plus/icons-vue': { Plus: {}, Delete: {} },
  }, { URLSearchParams })
  t.after(h.dispose)
  h.state.projects.value = [{ id: 10, can_write: true }]
  return h
}

function manualDraft(h) {
  h.state.openCreatePlanDialog()
  h.state.newPlanForm.name = 'Unsaved manual draft'
  h.state.newPlanForm.description = 'Keep my notes'
  h.state.newPlanForm.projects = [10]
  h.state.newPlanForm.testcases = [44]
}

function assertManualDraft(h) {
  assert.equal(h.state.newPlanForm.name, 'Unsaved manual draft')
  assert.equal(h.state.newPlanForm.description, 'Keep my notes')
  assert.deepEqual(plain(h.state.newPlanForm.testcases), [44])
  assert.equal(h.state.isCreatePlanDialogOpen.value, true)
}

test('late suite detail cannot replace a newly opened manual plan draft', async t => {
  const suite = deferred()
  const h = await planPage(t, path => path === '/testsuites/9/'
    ? suite.promise : Promise.resolve({ data: { results: [{ id: 8 }] } }))
  const pending = h.state.prefillPlanFromSuite()
  manualDraft(h)
  suite.resolve(suiteResponse)
  await pending
  assertManualDraft(h)
})

test('late suite options cannot mutate a manual plan opened while prefill was loading', async t => {
  const cases = deferred()
  const h = await planPage(t, async path => {
    if (path === '/testsuites/9/') return suiteResponse
    if (path.startsWith('/executions/plans/testcases_by_projects/')) return cases.promise
    return { data: [] }
  })
  const pending = h.state.prefillPlanFromSuite()
  await turn()
  manualDraft(h)
  cases.resolve({ data: { results: [{ id: 8 }] } })
  await pending
  assertManualDraft(h)
  assert.deepEqual(plain(h.state.filteredTestcases.value), [])
})

test('suite prefill ignores a detail response after the plan view unmounts', async t => {
  const suite = deferred()
  const h = await planPage(t, path => path === '/testsuites/9/'
    ? suite.promise : Promise.resolve({ data: [] }))
  const pending = h.state.prefillPlanFromSuite()
  h.dispose()
  suite.resolve(suiteResponse)
  await pending
  assert.equal(h.state.isCreatePlanDialogOpen.value, false)
  assert.equal(h.state.newPlanForm.name, '')
  assert.deepEqual(h.messages, [])
})

const oldAssignee = { id: 501, username: 'Old assignee' }
const otherAssignee = { id: 902, username: 'Eligible assignee' }
const options = {
  defectTypeOptions: [], priorityOptions: [], severityOptions: [], sourceOptions: [], statusOptions: [],
  getOptionLabel: (_options, value) => value, getOptionType: () => 'info',
}

async function defectPage(t, component, directory) {
  const calls = [], assignments = [], uploads = []
  const handlers = Object.fromEntries([
    'createDefect', 'updateDefect', 'uploadDefectAttachment', 'addDefectComment',
    'closeDefect', 'rejectDefect', 'reopenDefect', 'resolveDefect',
    'startProgressDefect', 'verifyDefect',
  ].map(name => [name, async () => ({})]))
  const h = await loadSfcSetup(`src/views/defects/${component}.vue`, {
    'vue-router': { useRoute: () => ({ params: { id: '15' } }), useRouter: () => ({ push() {}, back() {} }) },
    '@element-plus/icons-vue': { Back: {}, Edit: {}, Upload: {}, Download: {} },
    dayjs: { default: () => ({ format: () => '' }) },
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    '@/api/defects': {
      ...handlers,
      uploadDefectAttachment: async (...args) => uploads.push(args),
      assignDefect: async (id, payload) => assignments.push({ id, payload }),
      getDefect: async () => ({ data: {
        id: 15, title: 'Scoped defect', project: { id: 2 }, assignee: oldAssignee,
        capabilities: { can_edit: true, can_upload_attachment: true, status_actions: ['assign'] },
      } }),
      getDefectAssignees: async params => {
        calls.push(params)
        return directory(params)
      },
    },
    './options': options,
  }, { FormData: class { append() {} } })
  t.after(h.dispose)
  await h.mount()
  await turn()
  return { ...h, calls, assignments, uploads }
}

test('explicit selected:null clears a rejected detail assignee and prevents reopening it', async t => {
  let rejected = false
  const h = await defectPage(t, 'DefectDetail', async () => ({ data: {
    results: [otherAssignee], selected: rejected ? null : oldAssignee,
  } }))
  h.state.openAction('assign')
  assert.equal(h.state.actionForm.assignee_id, oldAssignee.id)
  rejected = true
  await h.state.searchAssignees('eligible')
  assert.equal(h.state.users.value.some(user => user.id === oldAssignee.id), false)
  assert.equal(h.state.actionForm.assignee_id, '')
  await h.state.submitAction()
  assert.deepEqual(h.assignments, [])
  h.state.openAction('assign')
  assert.equal(h.state.actionForm.assignee_id, '')
})

test('missing selected metadata preserves the known detail assignee label', async t => {
  const h = await defectPage(t, 'DefectDetail', async () => ({ data: { results: [otherAssignee] } }))
  assert.equal(h.state.users.value.some(user => user.id === oldAssignee.id), true)
  h.state.openAction('assign')
  assert.equal(h.state.actionForm.assignee_id, oldAssignee.id)
})

for (const failure of [false, true]) {
  test(`disposed defect form ignores late directory ${failure ? 'failure' : 'success'} and starts no new lookup`, async t => {
    const lookup = deferred()
    const h = await defectPage(t, 'DefectForm', async params => params.search
      ? lookup.promise : { data: { results: [], selected: oldAssignee } })
    const pending = h.state.searchAssignees('pending')
    const beforeUsers = plain(h.state.users.value)
    const beforeMessages = h.messages.length
    const beforeCalls = h.calls.length
    h.dispose()
    if (failure) lookup.reject(new Error('Obsolete lookup'))
    else lookup.resolve({ data: { results: [otherAssignee], selected: oldAssignee } })
    await pending
    await h.state.searchAssignees('after-dispose')
    assert.equal(h.calls.length, beforeCalls)
    assert.equal(h.messages.length, beforeMessages)
    assert.deepEqual(plain(h.state.users.value), beforeUsers)
    assert.equal(h.state.userOptionsLoading.value, false)
  })
}

test('successful defect uploads leave the uploader available for a second file', async t => {
  const h = await defectPage(t, 'DefectDetail', async () => ({ data: { results: [otherAssignee] } }))
  const file = { name: 'evidence.txt', uid: 'evidence-1', raw: { name: 'evidence.txt', size: 1 } }
  await h.state.uploadAttachment(file)
  assert.equal(h.state.uploadingAttachment.value, false)
  await h.state.uploadAttachment({ ...file, uid: 'evidence-2' })
  assert.equal(h.uploads.length, 2)
})

test('defect project switch retains the draft assignee until directory response resolves', async t => {
  const h = await defectPage(t, 'DefectForm', async params => params.search
    ? new Promise(() => {})
    : { data: { results: [oldAssignee], selected: oldAssignee } })
  h.state.form.assignee_id = oldAssignee.id
  h.state.selectedAssignee.value = oldAssignee
  h.state.form.project_id = 3
  const pending = h.state.handleProjectChange()
  assert.equal(h.state.form.assignee_id, oldAssignee.id)
  assert.deepEqual(plain(h.state.selectedAssignee.value), oldAssignee)
  h.dispose()
  await Promise.race([pending, new Promise(resolve => setTimeout(resolve, 10))])
})
