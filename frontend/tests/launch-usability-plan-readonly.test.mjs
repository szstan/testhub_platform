import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ref } from 'vue'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'
import * as workflows from '../src/utils/execution-workflows.mjs'

async function setup(t) {
  const writes = []
  const h = await loadSfcSetup('src/views/executions/ExecutionListView.vue', {
    '@/utils/api': { default: {
      get: async path => ({ data: path === '/executions/plans/7/' ? { id: 7, name: 'Shared plan', project_ids: [10], projects: ['Shared'], testcases: [] } : { results: [] } }),
      patch: async (...args) => writes.push(['patch', ...args]), delete: async (...args) => writes.push(['delete', ...args]),
    } },
    '@/utils/execution-workflows.mjs': workflows,
    'vue-router': { useRouter: () => ({ currentRoute: ref({ query: {} }), push() {} }) },
    '@element-plus/icons-vue': { Plus: {}, Delete: {} },
  }, { URLSearchParams })
  t.after(h.dispose)
  return { ...h, writes }
}

test('viewer plan controls fail closed while a mixed-project plan requires write access everywhere', async t => {
  const h = await setup(t)
  h.state.projects.value = [{ id: 10, can_write: false }, { id: 20, can_write: true }]
  assert.deepEqual(h.state.writableProjects.value.map(row => row.id), [20])
  assert.equal(h.state.canWritePlan({ project_ids: [10] }), false)
  assert.equal(h.state.canWritePlan({ project_ids: [20] }), true)
  assert.equal(h.state.canWritePlan({ project_ids: [10, 20] }), false)
  assert.equal(h.state.canWritePlan({ project_ids: [999] }), false)
})

test('a viewer cannot open create/edit or submit toggle/batch actions through handlers', async t => {
  const h = await setup(t)
  h.state.projects.value = [{ id: 10, can_write: false }]
  h.state.openCreatePlanDialog()
  assert.equal(h.state.isCreatePlanDialogOpen.value, false)
  await h.state.editPlan({ id: 7, project_ids: [10] })
  assert.equal(h.state.isEditPlanDialogOpen.value, false)
  await h.state.togglePlanStatus({ id: 7, project_ids: [10] })
  h.state.selectedPlans.value = [{ id: 7, project_ids: [10] }]
  await h.state.batchDeletePlans()
  assert.deepEqual(h.writes, [])
})
