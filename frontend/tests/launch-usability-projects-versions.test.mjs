import assert from 'node:assert/strict'
import test from 'node:test'
import dayjs from 'dayjs'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

const writableProject = { id: 1, name: 'Writable', can_write: true }
const readonlyProject = { id: 2, name: 'Readonly', can_write: false }
const readonlyVersion = {
  id: 31,
  name: 'Shared release',
  description: '',
  is_baseline: false,
  projects: [{ id: 1, name: 'Writable' }, { id: 2, name: 'Readonly' }],
  can_write: false,
}
const writerVersion = { ...readonlyVersion, id: 32, name: 'Writer release', projects: [writableProject], can_write: true }

async function versionHarness({ get, post, put, remove } = {}) {
  const calls = []
  const api = {
    get: get || (async url => url === '/projects/all/'
      ? { data: [writableProject, readonlyProject] }
      : { data: { results: [readonlyVersion, writerVersion], count: 2 } }),
    post: post || (async (...args) => { calls.push(['post', ...args]); return { data: {} } }),
    put: put || (async (...args) => { calls.push(['put', ...args]); return { data: {} } }),
    delete: remove || (async (...args) => { calls.push(['delete', ...args]); return { data: {} } }),
  }
  const h = await loadSfcSetup('src/views/versions/VersionList.vue', {
    '@/utils/api': { default: api },
    '@element-plus/icons-vue': { Plus: {}, Search: {}, Delete: {} },
    dayjs: { default: dayjs },
  })
  await h.mount()
  return { ...h, calls }
}

const projectRow = id => ({ id, name: `Project ${id}`, owner: { id: 99 }, can_manage: true, can_write: true })

async function projectHarness({ get, remove } = {}) {
  const api = {
    get: get || (async () => ({ data: { results: [projectRow(1)], count: 1 } })),
    delete: remove || (async () => ({ data: {} })),
  }
  const h = await loadSfcSetup('src/views/projects/ProjectList.vue', {
    '@/utils/api': { default: api },
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, isAdmin: false }) },
    'vue-router': { useRouter: () => ({ push() {} }) },
    dayjs: { default: dayjs },
  })
  await h.mount()
  return h
}

test('version writes fail closed for shared versions and form options use current writable capabilities', async t => {
  const h = await versionHarness()
  t.after(h.dispose)

  assert.deepEqual(h.state.writableProjects.value, [writableProject])
  assert.equal(h.state.createVersion(), true)
  assert.equal(h.state.editVersion(readonlyVersion), false)
  assert.equal(await h.state.deleteVersion(readonlyVersion), false)
  h.state.selectedVersions.value = [readonlyVersion]
  assert.equal(await h.state.batchDeleteVersions(), false)
  assert.equal(h.state.editVersion(writerVersion), true)
  h.state.versionFormRef.value = { validate: async () => true }
  h.state.versionForm.project_ids = [readonlyProject.id]
  assert.equal(await h.state.saveVersion(), false)
  assert.deepEqual(h.calls, [])
  h.state.versionForm.project_ids = [writableProject.id]
  assert.equal(await h.state.saveVersion(), true)
  assert.equal(h.calls[0][0], 'put')
})

test('version creation is unavailable when the current project response has no writers', async t => {
  const h = await versionHarness({
    get: async url => url === '/projects/all/'
      ? { data: [readonlyProject] }
      : { data: { results: [readonlyVersion], count: 1 } },
  })
  t.after(h.dispose)

  assert.deepEqual(h.state.writableProjects.value, [])
  assert.equal(h.state.createVersion(), false)
  assert.equal(h.state.versionDialogVisible.value, false)
})

test('project deletion on a now-out-of-range last page retries a valid page without stale rows', async t => {
  let deleted = false
  const requestedPages = []
  const h = await projectHarness({
    get: async (_url, { params }) => {
      requestedPages.push(params.page)
      if (params.page === 2 && deleted) throw Object.assign(new Error('Invalid page.'), { response: { status: 404 } })
      if (params.page === 1 && deleted) return { data: { results: [projectRow(21), projectRow(1)], count: 20 } }
      if (params.page === 2) return { data: { results: [projectRow(21)], count: 21 } }
      return { data: { results: [projectRow(1)], count: 21 } }
    },
    remove: async () => { deleted = true; return { data: {} } },
  })
  t.after(h.dispose)

  h.state.currentPage.value = 2
  await h.state.fetchProjects()
  assert.deepEqual(h.state.projects.value.map(row => row.id), [21])
  requestedPages.length = 0
  await h.state.deleteProject(projectRow(21))

  assert.deepEqual(requestedPages, [2, 1])
  assert.equal(h.state.currentPage.value, 1)
  assert.deepEqual(h.state.projects.value.map(row => row.id), [1])
  assert.equal(h.state.projects.value.some(row => row.id === 21), false)
})

test('batch deletion on the last version page restores a valid page and removes deleted rows', async t => {
  let deleted = false
  const requestedPages = []
  const h = await versionHarness({
    get: async (url, { params } = {}) => {
      if (url === '/projects/all/') return { data: [writableProject] }
      requestedPages.push(params.page)
      if (params.page === 2 && deleted) throw Object.assign(new Error('Invalid page.'), { response: { status: 404 } })
      if (params.page === 1 && deleted) return { data: { results: [writerVersion, readonlyVersion], count: 20 } }
      return params.page === 2
        ? { data: { results: [writerVersion], count: 21 } }
        : { data: { results: [readonlyVersion], count: deleted ? 20 : 21 } }
    },
    remove: async () => { deleted = true; return { data: {} } },
  })
  t.after(h.dispose)

  h.state.currentPage.value = 2
  await h.state.fetchVersions()
  h.state.selectedVersions.value = [writerVersion]
  requestedPages.length = 0
  await h.state.batchDeleteVersions()

  assert.deepEqual(requestedPages, [2, 1])
  assert.equal(h.state.currentPage.value, 1)
  assert.deepEqual(h.state.versions.value.map(row => row.id), [readonlyVersion.id])
  assert.equal(h.state.versions.value.some(row => row.id === writerVersion.id), false)
})

test('single version deletion on the last page recovers without restoring the deleted row', async t => {
  let deleted = false
  const requestedPages = []
  const h = await versionHarness({
    get: async (url, { params } = {}) => {
      if (url === '/projects/all/') return { data: [writableProject] }
      requestedPages.push(params.page)
      if (params.page === 2 && deleted) throw Object.assign(new Error('Invalid page.'), { response: { status: 404 } })
      return params.page === 2
        ? { data: { results: [writerVersion], count: 21 } }
        : { data: { results: [readonlyVersion], count: deleted ? 20 : 21 } }
    },
    remove: async () => { deleted = true; return { data: {} } },
  })
  t.after(h.dispose)

  h.state.currentPage.value = 2
  await h.state.fetchVersions()
  requestedPages.length = 0
  assert.equal(await h.state.deleteVersion(writerVersion), true)

  assert.deepEqual(requestedPages, [2, 1])
  assert.equal(h.state.currentPage.value, 1)
  assert.deepEqual(h.state.versions.value.map(row => row.id), [readonlyVersion.id])
})

test('out-of-range successful empty pages are normalized from the response count', async t => {
  const requestedPages = []
  const h = await projectHarness({
    get: async (_url, { params }) => {
      requestedPages.push(params.page)
      if (params.page === 3) return { data: { results: [], count: 20 } }
      return { data: { results: [projectRow(1)], count: 20 } }
    },
  })
  t.after(h.dispose)

  h.state.currentPage.value = 3
  requestedPages.length = 0
  await h.state.fetchProjects()

  assert.deepEqual(requestedPages, [3, 1])
  assert.equal(h.state.currentPage.value, 1)
  assert.deepEqual(h.state.projects.value.map(row => row.id), [1])
})
