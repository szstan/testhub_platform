import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const root = new URL('../', import.meta.url)
const read = path => readFile(new URL(path, root), 'utf8')

test('execution dataset UI exposes validity, fixture association, and explicit cleanup confirmation', async () => {
  const [view, api, english, chinese] = await Promise.all([
    read('src/views/executions/DatasetsPlugins.vue'),
    read('src/api/executions.js'),
    read('src/locales/lang/en/execution.js'),
    read('src/locales/lang/zh-cn/execution.js'),
  ])

  assert.match(view, /expires_at/)
  assert.match(view, /openFixtureCreate/)
  assert.match(view, /references: target\.references/)
  assert.match(view, /confirmed: true/)
  assert.match(view, /confirmCleanupPrompt/)
  assert.match(api, /export const prepareExecutionFixture/)
  assert.match(api, /export const confirmExecutionFixtureCleanup/)
  assert.match(api, /export const listExecutionFixtureAudits/)
  assert.match(english, /external resources/)
  assert.match(chinese, /不会连接外部资源/)
  assert.match(english, /allFixtureStatuses/)
  assert.match(chinese, /allFixtureStatuses/)
})

test('fixture queue pages and filters on the server, rejects stale responses, and keeps the chosen cleanup ID', async t => {
  const stale = deferred()
  const confirmation = deferred()
  const requests = []
  const cleanups = []
  const api = Object.fromEntries([
    'createExecutionDataMatrix', 'createExecutionDataset', 'deleteExecutionDataMatrix', 'listExecutionDataMatrices',
    'listExecutionDatasets', 'listExecutionFixtures', 'listExecutionPlugins', 'prepareExecutionFixture',
    'confirmExecutionFixtureCleanup', 'updateExecutionDataMatrix', 'updateExecutionDataset',
  ].map(name => [name, async () => ({ data: {} })]))
  api.listExecutionFixtures = async params => {
    requests.push({ ...params })
    if (params.project === 1) return stale.promise
    if (params.project === 2 && params.page === 1) return { data: { count: 41, results: [{ id: 201, project: 2, status: 'created' }] } }
    if (params.project === 2 && params.page === 2) return { data: { count: 41, results: [{ id: 221, project: 2, status: 'created', cleanup_required: true, references: { user: 'fixture-221' } }] } }
    return { data: { count: 1, results: [{ id: 301, project: params.project, status: params.status || 'created' }] } }
  }
  api.confirmExecutionFixtureCleanup = async (id, data) => { cleanups.push({ id, data }); return { data: {} } }
  const harness = await loadSfcSetup('src/views/executions/DatasetsPlugins.vue', { '@/api/executions': api }, { confirm: () => confirmation.promise })
  t.after(harness.dispose)
  const state = harness.state

  state.fixtureFilters.project = 1
  const oldRequest = state.changeFixtureFilters()
  state.fixtureFilters.project = 2
  state.fixtureFilters.status = 'created'
  await state.changeFixtureFilters()
  stale.resolve({ data: { count: 1, results: [{ id: 101, project: 1, status: 'created' }] } })
  await oldRequest
  assert.deepEqual([state.fixtures.value[0].id, state.fixturePagination.value.total, state.fixturesLoadError.value], [201, 41, false])

  await state.changeFixturePage(2)
  assert.deepEqual([state.fixtures.value[0].id, state.fixturePagination.value.page], [221, 2])
  assert.deepEqual(requests.slice(0, 3).map(({ project, page, page_size, status }) => [project, page, page_size, status]), [
    [1, 1, 20, undefined], [2, 1, 20, 'created'], [2, 2, 20, 'created'],
  ])

  const pendingCleanup = state.confirmFixtureCleanup(state.fixtures.value[0])
  assert.equal(state.cleanupTarget.value.id, 221)
  state.fixtureFilters.project = 3
  await state.changeFixtureFilters()
  assert.equal(state.cleanupTarget.value.id, 221)
  confirmation.resolve(true)
  await pendingCleanup
  assert.deepEqual(plain(cleanups), [{ id: 221, data: { confirmed: true, references: { user: 'fixture-221' } } }])
  assert.equal(state.cleanupTarget.value, null)
})
