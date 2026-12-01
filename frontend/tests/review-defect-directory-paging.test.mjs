import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { reactive } from 'vue'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const pageOneUser = { id: 1, username: 'page-one-user' }
const pageTwoUser = { id: 501, username: 'page-two-selected' }
const remoteUser = { id: 902, username: 'remote-query-match' }
const emptyOptions = {
  defectTypeOptions: [],
  priorityOptions: [],
  severityOptions: [],
  sourceOptions: [],
  statusOptions: [],
  getOptionLabel: (_options, value) => value,
  getOptionType: () => 'info'
}

async function setup(component, directoryRequest, projectRequest) {
  const directoryCalls = []
  const apiCalls = []
  const getDefectAssignees = async params => {
    directoryCalls.push({ ...params })
    return directoryRequest
      ? directoryRequest(params)
      : { data: {
          count: 41,
          next: '?page=2',
          previous: null,
          results: params.search ? [remoteUser] : [pageOneUser],
          selected: params.selected_id ? pageTwoUser : null
        } }
  }
  const api = { get: async path => {
    apiCalls.push(path)
    if (path === '/projects/' || path === '/projects/all/') {
      if (projectRequest) return projectRequest()
      return { data: [{ id: 2, name: 'Scoped project' }, { id: 3, name: 'Next project' }] }
    }
    if (path === '/versions/projects/2/versions/' || path === '/versions/projects/3/versions/') return { data: [] }
    return { data: [] }
  } }
  const defect = {
    id: 15,
    title: 'Scoped defect',
    project: { id: 2 },
    assignee: pageTwoUser,
    capabilities: { can_edit: true, status_actions: ['assign'] }
  }
  const h = await loadSfcSetup(`src/views/defects/${component}.vue`, {
    'vue-router': {
      useRoute: () => reactive({ params: component === 'DefectDetail' || component === 'DefectForm' ? { id: '15' } : {} }),
      useRouter: () => ({ push() {}, back() {} })
    },
    '@element-plus/icons-vue': { Back: {}, Edit: {}, Upload: {}, Download: {}, Plus: {}, Search: {} },
    dayjs: { default: () => ({ format: () => '' }) },
    '@/utils/api': { default: api },
    '@/api/defects': {
      getDefectAssignees,
      getDefect: async () => ({ data: defect }),
      getDefects: async () => ({ data: { count: 0, results: [] } }),
      bulkActionDefects: async () => {},
      exportDefects: async () => {},
      createDefect: async () => {},
      updateDefect: async () => {},
      uploadDefectAttachment: async () => {},
      addDefectComment: async () => {},
      assignDefect: async () => {},
      closeDefect: async () => {},
      rejectDefect: async () => {},
      reopenDefect: async () => {},
      resolveDefect: async () => {},
      startProgressDefect: async () => {},
      verifyDefect: async () => {}
    },
    './options': emptyOptions
  })
  await h.mount()
  await new Promise(resolve => setImmediate(resolve))
  return { ...h, directoryCalls, apiCalls }
}

test('list disposal suppresses late filter/batch errors and new directory work', async t => {
  const filter = deferred()
  const batch = deferred()
  const h = await setup('DefectList', params => {
    if (params.search === 'pending-filter') return filter.promise
    if (params.search === 'pending-batch') return batch.promise
    return { data: { results: [pageOneUser], selected: null } }
  })
  t.after(h.dispose)
  const filterLoad = h.state.fetchUsers('pending-filter')
  const batchLoad = h.state.fetchBatchUsers('pending-batch')
  const calls = h.directoryCalls.length
  const messages = h.messages.length
  h.dispose()
  filter.reject(new Error('obsolete filter failure'))
  batch.reject(new Error('obsolete batch failure'))
  await Promise.all([filterLoad, batchLoad])
  await h.state.fetchUsers()
  await h.state.fetchBatchUsers()
  assert.equal(h.messages.length, messages, 'late directory failures must not notify the next view')
  assert.equal(h.directoryCalls.length, calls, 'disposed pickers must not start more requests')
  assert.equal(h.state.assigneeOptionsLoading.value, false)
  assert.equal(h.state.batchAssigneeOptionsLoading.value, false)
})

test('late project initialization cannot start a directory request after list disposal', async t => {
  const projects = deferred()
  const h = await setup('DefectList', undefined, () => projects.promise)
  t.after(h.dispose)
  assert.equal(h.directoryCalls.length, 0)
  h.dispose()
  projects.resolve({ data: [{ id: 99, name: 'Late project' }] })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(h.directoryCalls.length, 0, 'the mounted continuation must respect disposal')
  assert.deepEqual(plain(h.state.projects.value), [], 'late initialization must not change disposed state')
})

const optionsFor = (state, component, batch = false) => {
  const options = component === 'DefectList' && batch ? state.batchUsers : state.users
  return options?.value ?? options
}

test('defect assignee pickers use bounded remote queries and keep a scoped selection outside page one', async t => {
  for (const component of ['DefectList', 'DefectForm', 'DefectDetail']) {
    const h = await setup(component)
    t.after(h.dispose)

    if (component === 'DefectList') {
      h.state.filters.project = 2
      h.state.filters.assignee = pageTwoUser.id
      await h.state.fetchUsers()
    }

    const initial = h.directoryCalls.at(-1)
    assert.equal(initial.page, 1, `${component} starts from page one`)
    assert.equal(initial.page_size, 20, `${component} requests a bounded page`)
    assert.equal(String(initial.project_id), '2', `${component} scopes options to the selected project`)
    assert.equal(String(initial.selected_id), String(pageTwoUser.id), `${component} resolves the selected id separately`)
    assert.ok(optionsFor(h.state, component).some(user => user.id === pageTwoUser.id), `${component} retains the page-two selection`)

    await h.state.searchAssignees('remote-query')
    const remote = h.directoryCalls.at(-1)
    assert.equal(remote.search, 'remote-query')
    assert.equal(remote.page, 1)
    assert.equal(remote.page_size, 20)
    assert.ok(optionsFor(h.state, component).some(user => user.id === remoteUser.id))
    assert.ok(optionsFor(h.state, component).some(user => user.id === pageTwoUser.id))
    assert.ok(!h.apiCalls.includes('/users/'))
  }
})

test('list batch assignment has its own bounded remote directory and selected-id lookup', async t => {
  const h = await setup('DefectList')
  t.after(h.dispose)
  h.state.batchPayload.assignee_id = pageTwoUser.id
  await h.state.fetchBatchUsers()
  assert.equal(String(h.directoryCalls.at(-1).selected_id), String(pageTwoUser.id))
  assert.equal(h.directoryCalls.at(-1).project_id, undefined)
  assert.ok(optionsFor(h.state, 'DefectList', true).some(user => user.id === pageTwoUser.id))
  await h.state.searchBatchAssignees('remote-query')
  assert.equal(h.directoryCalls.at(-1).search, 'remote-query')
  assert.equal(h.directoryCalls.at(-1).page_size, 20)
  assert.ok(optionsFor(h.state, 'DefectList', true).some(user => user.id === remoteUser.id))
  assert.ok(!h.apiCalls.includes('/users/'))
})

test('list filter retains its selection when selected metadata is missing and honors explicit null', async t => {
  let responseMode = 'resolved'
  const h = await setup('DefectList', async params => {
    if (responseMode === 'incomplete') return { data: { count: 1, results: [pageOneUser] } }
    if (responseMode === 'invalidated') return { data: { count: 1, results: [pageOneUser], selected: null } }
    return { data: {
      count: 2,
      results: [pageOneUser],
      selected: params.selected_id ? pageTwoUser : null
    } }
  })
  t.after(h.dispose)

  h.state.filters.project = 2
  h.state.filters.assignee = pageTwoUser.id
  await h.state.fetchUsers()
  assert.ok(optionsFor(h.state, 'DefectList').some(user => user.id === pageTwoUser.id))
  responseMode = 'incomplete'
  await h.state.fetchUsers()
  assert.equal(h.state.filters.assignee, pageTwoUser.id)
  assert.equal(optionsFor(h.state, 'DefectList').find(user => user.id === pageTwoUser.id)?.username, pageTwoUser.username)
  responseMode = 'invalidated'
  await h.state.fetchUsers()
  assert.equal(h.state.filters.assignee, '')
  assert.ok(!optionsFor(h.state, 'DefectList').some(user => user.id === pageTwoUser.id))
})

test('batch picker retains its selection when selected metadata is missing and honors explicit null', async t => {
  let responseMode = 'resolved'
  const h = await setup('DefectList', async params => {
    if (responseMode === 'incomplete') return { data: { count: 1, results: [pageOneUser] } }
    if (responseMode === 'invalidated') return { data: { count: 1, results: [pageOneUser], selected: null } }
    return { data: {
      count: 2,
      results: [pageOneUser],
      selected: params.selected_id ? pageTwoUser : null
    } }
  })
  t.after(h.dispose)

  h.state.batchPayload.assignee_id = pageTwoUser.id
  await h.state.fetchBatchUsers()
  assert.ok(optionsFor(h.state, 'DefectList', true).some(user => user.id === pageTwoUser.id))
  responseMode = 'incomplete'
  await h.state.fetchBatchUsers()
  assert.equal(h.state.batchPayload.assignee_id, pageTwoUser.id)
  assert.equal(optionsFor(h.state, 'DefectList', true).find(user => user.id === pageTwoUser.id)?.username, pageTwoUser.username)
  responseMode = 'invalidated'
  await h.state.fetchBatchUsers()
  assert.equal(h.state.batchPayload.assignee_id, '')
  assert.ok(!optionsFor(h.state, 'DefectList', true).some(user => user.id === pageTwoUser.id))
})

test('project-change lookup failure retains the list filter ID and label', async t => {
  let unavailable = false
  const h = await setup('DefectList', async params => {
    if (unavailable) throw new Error('directory unavailable')
    return { data: {
      count: 2,
      results: [pageOneUser],
      selected: params.selected_id ? pageTwoUser : null
    } }
  })
  t.after(h.dispose)

  h.state.filters.project = 2
  h.state.filters.assignee = pageTwoUser.id
  await h.state.fetchUsers()
  assert.ok(optionsFor(h.state, 'DefectList').some(user => user.id === pageTwoUser.id))

  unavailable = true
  h.state.filters.project = 3
  await h.state.handleProjectFilterChange()
  assert.equal(h.state.filters.assignee, pageTwoUser.id)
  assert.equal(optionsFor(h.state, 'DefectList').find(user => user.id === pageTwoUser.id)?.username, pageTwoUser.username)
})

test('batch lookup failure retains its selected ID and label', async t => {
  let unavailable = false
  const h = await setup('DefectList', async params => {
    if (unavailable) throw new Error('directory unavailable')
    return { data: {
      count: 2,
      results: [pageOneUser],
      selected: params.selected_id ? pageTwoUser : null
    } }
  })
  t.after(h.dispose)

  h.state.batchPayload.assignee_id = pageTwoUser.id
  await h.state.fetchBatchUsers()
  assert.ok(optionsFor(h.state, 'DefectList', true).some(user => user.id === pageTwoUser.id))

  unavailable = true
  await h.state.fetchBatchUsers()
  assert.equal(h.state.batchPayload.assignee_id, pageTwoUser.id)
  assert.equal(optionsFor(h.state, 'DefectList', true).find(user => user.id === pageTwoUser.id)?.username, pageTwoUser.username)
})

test('form project changes ignore stale directory responses and surface lookup errors', async t => {
  const first = deferred()
  let rejectNext = false
  const h = await setup('DefectForm', async params => {
    if (String(params.project_id) === '2' && params.search === 'pending') return first.promise
    if (rejectNext) throw new Error('directory unavailable')
    return { data: { count: 1, results: [{ id: 3, username: 'current-project-user' }], selected: null } }
  })
  t.after(h.dispose)

  h.state.form.project_id = 2
  const oldProjectRequest = h.state.searchAssignees('pending')
  h.state.form.project_id = 3
  await h.state.handleProjectChange()
  first.resolve({ data: { count: 1, results: [{ id: 2, username: 'stale-project-user' }], selected: null } })
  await oldProjectRequest
  assert.deepEqual(plain(h.state.users.value).map(user => user.username), ['current-project-user'])

  rejectNext = true
  h.state.form.project_id = 4
  await h.state.handleProjectChange()
  assert.ok(Boolean(h.state.userOptionsError.value))
  assert.deepEqual(plain(h.state.users.value), [])
})

test('an incomplete lookup or transient failure does not erase the selected assignee draft', async t => {
  const h = await setup('DefectForm', async params => {
    if (String(params.project_id) === '2') return { data: { count: 1, results: [], selected: pageTwoUser } }
    if (String(params.project_id) === '3') return { data: { count: 0, results: [] } }
    throw new Error('temporary scoped directory failure')
  })
  t.after(h.dispose)
  assert.equal(h.state.form.assignee_id, pageTwoUser.id)
  h.state.form.project_id = 3
  await h.state.handleProjectChange()
  assert.equal(h.state.form.assignee_id, pageTwoUser.id)
  h.state.form.project_id = 4
  await h.state.handleProjectChange()
  assert.equal(h.state.form.assignee_id, pageTwoUser.id)
  assert.ok(h.state.userOptionsError.value)
})

test('all defect assignee controls use remote search rather than local or global directory enumeration', async () => {
  for (const component of ['DefectList', 'DefectForm', 'DefectDetail']) {
    const source = await readFile(new URL(`../src/views/defects/${component}.vue`, import.meta.url), 'utf8')
    assert.ok(source.includes('remote-method='), `${component} exposes remote assignee search`)
    assert.ok(!source.includes("api.get('/users/')"), `${component} avoids the global users directory`)
  }
})
