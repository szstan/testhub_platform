import assert from 'node:assert/strict'
import { test } from 'node:test'
import { reactive } from 'vue'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

async function setup(projectRequest) {
  const calls = []
  const h = await loadSfcSetup('src/views/defects/DefectForm.vue', {
    'vue-router': { useRoute: () => reactive({ params: {} }), useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': { Back: {}, Upload: {} },
    '@/utils/api': { default: { get: async path => { calls.push(path); return projectRequest(path) } } },
    '@/api/defects': {
      getDefect: async () => ({ data: {} }), createDefect: async () => {},
      updateDefect: async () => {}, uploadDefectAttachment: async () => {},
      getDefectAssignees: async () => ({ data: { results: [], selected: null } })
    },
    './options': { defectTypeOptions: [], priorityOptions: [], severityOptions: [], sourceOptions: [] }
  })
  await h.mount()
  await new Promise(resolve => setImmediate(resolve))
  return { ...h, calls }
}

test('defect creation offers writable projects beyond the first page and excludes read-only choices', async t => {
  const projects = Array.from({ length: 25 }, (_, index) => ({ id: index + 1, name: `Project ${index + 1}`, can_write: true }))
  projects.push({ id: 101, name: 'Read only', can_write: false }, { id: 102, name: 'Unknown capability' })
  const h = await setup(async path => path === '/projects/all/'
    ? { data: projects }
    : { data: { count: 27, next: '?page=2', results: projects.slice(0, 20) } })
  t.after(h.dispose)
  assert.deepEqual(h.calls, ['/projects/all/'])
  assert.deepEqual(plain(h.state.projects.value).map(row => row.id), projects.slice(0, 25).map(row => row.id))
  assert.ok(h.state.projects.value.some(row => row.id === 25))
})

test('project options ignore a pending response after leaving the defect form', async t => {
  const response = deferred()
  let pending = false
  const h = await setup(() => pending ? response.promise : Promise.resolve({ data: [] }))
  t.after(h.dispose)
  pending = true
  const load = h.state.fetchProjects()
  h.dispose()
  response.resolve({ data: [{ id: 25, name: 'Late project', can_write: true }] })
  await load
  assert.deepEqual(plain(h.state.projects.value), [])
})
