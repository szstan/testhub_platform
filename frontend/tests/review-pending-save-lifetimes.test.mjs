import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { reactive } from 'vue'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'
import * as workflows from '../src/utils/execution-workflows.mjs'
import * as planForm from '../src/views/executions/plan-form.mjs'

const turn = () => new Promise(resolve => setImmediate(resolve))

test('review form disables its inputs while a save is pending', async () => {
  const source = await readFile(new URL('../src/views/reviews/ReviewForm.vue', import.meta.url), 'utf8')
  assert.match(source, /:disabled="isReadOnly \|\| saving"/)
})

test('late plan A save cannot close or reset plan B dialog', async t => {
  const response = deferred()
  const route = reactive({ query: {} })
  const h = await loadSfcSetup('src/views/executions/ExecutionListView.vue', {
    '@/utils/api': { default: {
      get: async path => {
        if (path === '/executions/plans/1/' || path === '/executions/plans/2/') {
          const id = Number(path.match(/\d+/)[0])
          return { data: { id, name: `Plan ${id}`, description: '', project_ids: [10], version_id: null, testcases: [{ id: id * 10 }], assignees: [], is_active: true } }
        }
        if (path.startsWith('/executions/plans/eligible-assignees/')) return { data: [] }
        return { data: { results: [{ id: 10 }], count: 1 } }
      },
      put: () => response.promise,
    } },
    '@/utils/execution-workflows.mjs': workflows,
    './plan-form.mjs': planForm,
    'vue-router': { useRouter: () => ({ currentRoute: { value: route }, push() {} }) },
    '@element-plus/icons-vue': { Plus: {}, Delete: {} },
  }, { URLSearchParams })
  t.after(h.dispose)
  h.state.projects.value = [{ id: 10, name: 'Project 10', can_write: true }]
  await h.state.editPlan({ id: 1 })
  h.state.editPlanFormRef.value = { validate: async () => true, resetFields() {}, clearValidate() {} }
  const pending = h.state.updatePlan()
  await turn()
  h.state.isEditPlanDialogOpen.value = false
  await h.state.editPlan({ id: 2 })
  h.state.editPlanForm.description = 'Plan B unsaved draft'
  response.resolve({ data: {} })
  await pending
  console.log('DEBUG PLAN', h.state.isEditPlanDialogOpen.value, h.state.editPlanForm.id, h.state.editPlanForm.description)
  assert.equal(h.state.isEditPlanDialogOpen.value, true)
  assert.equal(h.state.editPlanForm.id, 2)
  assert.equal(h.state.editPlanForm.description, 'Plan B unsaved draft')
})

test('unmounted defect create validation cannot issue a late write', async t => {
  const validation = deferred()
  const calls = []
  const route = reactive({ params: {}, query: {} })
  const h = await loadSfcSetup('src/views/defects/DefectForm.vue', {
    'vue-router': { useRoute: () => route, useRouter: () => ({ push() {}, back() {} }) },
    '@element-plus/icons-vue': { Back: {}, Upload: {} },
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    '@/api/defects': {
      getDefect: async () => ({ data: {} }),
      createDefect: async payload => { calls.push(payload); return { data: { id: 1 } } },
      updateDefect: async () => ({}), uploadDefectAttachment: async () => ({}),
    },
    './options': { defectTypeOptions: [], priorityOptions: [], severityOptions: [], sourceOptions: [] },
  })
  t.after(h.dispose)
  h.state.form.title = 'Late draft'
  h.state.form.project_id = 10
  h.state.formRef.value = { validate: () => validation.promise }
  const pending = h.state.submitForm()
  h.dispose()
  validation.resolve(true)
  await pending
  assert.deepEqual(calls, [])
})
