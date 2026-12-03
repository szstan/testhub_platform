import assert from 'node:assert/strict'
import test from 'node:test'
import { loadSfcSetup, deferred, plain } from './helpers/sfc-setup.mjs'
import * as workflows from '../src/utils/execution-workflows.mjs'
import * as planForm from '../src/views/executions/plan-form.mjs'

const turn = async () => { await new Promise(resolve => setImmediate(resolve)) }

async function planPage(t, get, apiOverrides = {}) {
  const h = await loadSfcSetup('src/views/executions/ExecutionListView.vue', {
    '@/utils/api': { default: { get, post: async () => ({ data: {} }), put: async () => ({ data: {} }), ...apiOverrides } },
    '@/utils/execution-workflows.mjs': workflows,
    './plan-form.mjs': planForm,
    'vue-router': { useRouter: () => ({ currentRoute: { value: { query: {} } }, push() {} }) },
    '@element-plus/icons-vue': { Plus: {}, Delete: {} },
  }, { URLSearchParams })
  t.after(h.dispose)
  h.state.projects.value = [
    { id: 10, name: 'Project 10', can_write: true },
    { id: 20, name: 'Project 20', can_write: true },
  ]
  return h
}

const planDetail = (id, projectId) => ({
  data: {
    id,
    name: `Plan ${id}`,
    description: '',
    project_ids: [projectId],
    version_id: null,
    testcases: [{ id: id * 10 }],
    assignees: [],
    is_active: true,
  },
})

function editOptions(get, casesByProject = {}) {
  return async path => {
    if (path.startsWith('/executions/plans/eligible-assignees/')) return { data: [] }
    if (path.startsWith('/executions/plans/testcases_by_projects/')) {
      const projectId = Number(new URL(path, 'http://testhub.local').searchParams.get('project_ids'))
      return casesByProject[projectId] || { data: { results: [{ id: projectId * 10 }] } }
    }
    return get(path)
  }
}

test('plan create and update send writable description, projects, cases, assignees and active state', async t => {
  const calls = []
  const h = await planPage(t, async path => {
    if (path === '/executions/plans/') return { data: { results: [], count: 0 } }
    return { data: { results: [] } }
  }, {
    post: async (url, data) => { calls.push({ method: 'post', url, data: plain(data) }); return { data: { id: 50 } } },
    put: async (url, data) => { calls.push({ method: 'put', url, data: plain(data) }); return { data: { id: 51, ...data } } },
  })
  h.state.openCreatePlanDialog()
  Object.assign(h.state.newPlanForm, {
    name: 'Create plan', description: 'Create scope', projects: [10], version: null,
    testcases: [101], assignees: [7],
  })
  h.state.planFormRef.value = { validate: async () => true, resetFields() {}, clearValidate() {} }
  await h.state.createPlan()
  assert.deepEqual(calls[0], { method: 'post', url: '/executions/plans/', data: {
    name: 'Create plan', description: 'Create scope', projects: [10], version: null,
    testcases: [101], assignees: [7],
  } })

  Object.assign(h.state.editPlanForm, {
    id: 51, name: 'Updated plan', description: 'Updated scope', projects: [10], version: null,
    testcases: [101], assignees: [7], is_active: false,
  })
  h.state.isEditPlanDialogOpen.value = true
  h.state.editPlanFormRef.value = { validate: async () => true, resetFields() {}, clearValidate() {} }
  await h.state.updatePlan()
  assert.deepEqual(calls[1], { method: 'put', url: '/executions/plans/51/', data: {
    name: 'Updated plan', description: 'Updated scope', projects: [10], version: null,
    testcases: [101], assignees: [7], is_active: false,
  } })
})

test('late detail for an older requested plan cannot replace the newer selection', async t => {
  const olderDetail = deferred()
  const newerDetail = deferred()
  const h = await planPage(t, editOptions(path => {
    if (path === '/executions/plans/1/') return olderDetail.promise
    if (path === '/executions/plans/2/') return newerDetail.promise
    throw new Error(`Unexpected request ${path}`)
  }))

  const older = h.state.editPlan({ id: 1 })
  const newer = h.state.editPlan({ id: 2 })
  newerDetail.resolve(planDetail(2, 20))
  await newer
  assert.equal(h.state.editPlanForm.id, 2)
  assert.equal(h.state.isEditPlanDialogOpen.value, true)

  olderDetail.resolve(planDetail(1, 10))
  await older
  assert.equal(h.state.editPlanForm.id, 2)
  assert.equal(h.state.editPlanForm.name, 'Plan 2')
  assert.equal(h.state.isEditPlanDialogOpen.value, true)
})

test('late case options cannot reopen or overwrite a changed edit context', async t => {
  const olderCases = deferred()
  const h = await planPage(t, editOptions(path => {
    if (path === '/executions/plans/1/') return Promise.resolve(planDetail(1, 10))
    throw new Error(`Unexpected request ${path}`)
  }, { 10: olderCases.promise }))

  const pending = h.state.editPlan({ id: 1 })
  await turn()
  h.state.editPlanForm.id = 99
  h.state.editPlanForm.name = 'Current user selection'
  h.state.isEditPlanDialogOpen.value = false

  olderCases.resolve({ data: { results: [{ id: 10 }] } })
  await pending
  assert.equal(h.state.editPlanForm.id, 99)
  assert.equal(h.state.editPlanForm.name, 'Current user selection')
  assert.equal(h.state.isEditPlanDialogOpen.value, false)
  assert.deepEqual(plain(h.state.editPlanForm.testcases), [])
})
