import assert from 'node:assert/strict'
import { test } from 'node:test'
import { reactive } from 'vue'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const self = { id: 1, username: 'owner' }
const writer = { id: 4, username: 'project-writer' }
const options = {
  defectTypeOptions: [],
  priorityOptions: [],
  severityOptions: [],
  sourceOptions: [],
  statusOptions: [],
  getOptionLabel: (_options, value) => value,
  getOptionType: () => 'info'
}
const defectApi = {
  getDefect: async () => ({ data: {
    id: 15,
    title: 'Defect',
    project: { id: 2 },
    capabilities: { can_edit: true, can_comment: true, can_upload_attachment: true, status_actions: ['assign'] }
  } }),
  getDefects: async () => ({ data: { count: 0, results: [] } }),
  bulkActionDefects: async () => {},
  exportDefects: async () => {},
  addDefectComment: async () => {},
  assignDefect: async () => {},
  closeDefect: async () => {},
  rejectDefect: async () => {},
  reopenDefect: async () => {},
  resolveDefect: async () => {},
  startProgressDefect: async () => {},
  uploadDefectAttachment: async () => {},
  verifyDefect: async () => {}
}

async function setup(component, { getAssignees } = {}) {
  const calls = []
  const directoryCalls = []
  const api = { get: async path => {
    calls.push(path)
    if (path === '/projects/' || path === '/projects/all/') return { data: [{ id: 2, name: 'Shared', can_write: true }] }
    return { data: [] }
  } }
  const getDefectAssignees = async params => {
    directoryCalls.push({ ...params })
    if (getAssignees) return getAssignees(params)
    return { data: {
      count: 2,
      next: null,
      previous: null,
      results: [self, writer],
      selected: params.selected_id ? [self, writer].find(user => String(user.id) === String(params.selected_id)) || null : null
    } }
  }
  const h = await loadSfcSetup(`src/views/defects/${component}.vue`, {
    'vue-router': {
      useRoute: () => reactive({ params: component === 'DefectDetail' ? { id: '15' } : {} }),
      useRouter: () => ({ push() {}, back() {} })
    },
    '@element-plus/icons-vue': { Back: {}, Edit: {}, Upload: {}, Download: {}, Plus: {}, Search: {} },
    dayjs: { default: () => ({ format: () => '' }) },
    '@/utils/api': { default: api },
    '@/api/defects': {
      createDefect: async () => {},
      updateDefect: async () => {},
      getDefectAssignees,
      ...defectApi
    },
    './options': options
  })
  await h.mount()
  await new Promise(resolve => setImmediate(resolve))
  return { ...h, calls, directoryCalls }
}

test('ordinary reporter can select active project peers through the bounded defect directory', async t => {
  const h = await setup('DefectForm')
  t.after(h.dispose)
  h.state.form.project_id = 2
  await h.state.handleProjectChange()
  assert.deepEqual(plain(h.state.users.value).map(user => user.id).sort(), [1, 4])
  assert.equal(h.directoryCalls.at(-1).project_id, 2)
  assert.equal(h.directoryCalls.at(-1).page_size, 20)
  assert.ok(!h.calls.includes('/users/'))
})

test('detail assignment uses the loaded defect project and bounded assignee options', async t => {
  const h = await setup('DefectDetail')
  t.after(h.dispose)
  assert.deepEqual(plain(h.state.users.value).map(user => user.id).sort(), [1, 4])
  assert.equal(h.directoryCalls.at(-1).project_id, 2)
  assert.equal(h.directoryCalls.at(-1).page_size, 20)
  assert.ok(!h.calls.includes('/users/'))
})

test('list filters and bulk assignment use separate bounded directory queries', async t => {
  const h = await setup('DefectList')
  t.after(h.dispose)
  await h.state.fetchUsers()
  const filterRequest = h.directoryCalls.at(-1)
  assert.deepEqual(plain(h.state.users.value).map(user => user.id).sort(), [1, 4])
  await h.state.fetchBatchUsers()
  assert.deepEqual(plain(h.state.batchUsers.value).map(user => user.id).sort(), [1, 4])
  assert.equal(filterRequest.page_size, 20)
  assert.equal(filterRequest.project_id, undefined)
  assert.equal(h.directoryCalls.at(-1).page_size, 20)
  assert.equal(h.directoryCalls.at(-1).project_id, undefined)
  assert.ok(!h.calls.includes('/users/'))
})

test('a late project lookup cannot replace current options', async t => {
  const earlier = deferred()
  const h = await setup('DefectForm', { getAssignees: params => {
    if (String(params.project_id) === '2') return earlier.promise
    if (String(params.project_id) === '3') return { data: { count: 1, results: [{ id: 8, username: 'other-project' }], selected: null } }
    return { data: { count: 0, results: [], selected: null } }
  } })
  t.after(h.dispose)
  h.state.form.project_id = 2
  const first = h.state.handleProjectChange()
  h.state.form.project_id = 3
  await h.state.handleProjectChange()
  earlier.resolve({ data: { count: 1, results: [writer], selected: null } })
  await first
  assert.deepEqual(plain(h.state.users.value).map(user => user.id), [8])
})
