import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { reactive, nextTick } from 'vue'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const projects = [{ id: 7, name: 'P7', can_write: true }, { id: 9, name: 'P9', can_write: true }]
const projectFor = id => projects.find(project => project.id === id)
const review = (id, projectId = 7, extra = {}) => ({
  id, title: `Review ${id}`, description: `Scope ${id}`, projects: [projectFor(projectId)],
  priority: 'medium', deadline: '2026-12-10T10:00:00Z',
  testcases: [{ id: id * 10, title: `Case ${id}` }],
  assignments: [{ reviewer: { id: projectId + 1 } }], template: null, status: 'pending', ...extra,
})
const template = (id, projectId) => ({
  id, name: `Template ${id}`, project: [projectFor(projectId)],
  default_reviewers: [{ id: projectId + 1 }],
})
const flush = async () => { await nextTick(); await new Promise(resolve => setImmediate(resolve)); await nextTick() }

async function page(t, { route = { params: { id: '1' }, query: {} }, get, put, post } = {}) {
  const currentRoute = reactive(route)
  const calls = [], navigations = []
  let searchTask = null
  const defaultGet = async (url, options = {}) => {
    if (url === '/projects/') return { data: projects }
    if (url === '/reviews/reviews/eligible-reviewers/') {
      return { data: String(options.params.projects).split(',').map(id => ({ id: Number(id) + 1 })) }
    }
    if (url === '/testcases/') {
      const project = Number(String(options.params.project).split(',')[0])
      return { data: { results: [{ id: project * 10 }], count: 1 } }
    }
    if (url === '/reviews/review-templates/') return { data: { results: [], count: 0 } }
    const detail = url.match(/^\/reviews\/reviews\/(\d+)\/$/)
    if (detail) return { data: review(Number(detail[1]), Number(detail[1]) === 2 ? 9 : 7) }
    const preset = url.match(/^\/reviews\/review-templates\/(\d+)\/$/)
    if (preset) return { data: template(Number(preset[1]), Number(preset[1]) === 12 ? 9 : 7) }
    throw new Error(`Unexpected GET ${url}`)
  }
  const api = {
    get: async (url, options = {}) => {
      calls.push({ method: 'get', url, options: plain(options) })
      return get ? get(url, options, defaultGet) : defaultGet(url, options)
    },
    put: async (url, data) => {
      calls.push({ method: 'put', url, data: plain(data) })
      return put ? put(url, data) : { data: {} }
    },
    post: async (url, data) => {
      calls.push({ method: 'post', url, data: plain(data) })
      return post ? post(url, data) : { data: { id: 99 } }
    },
  }
  const h = await loadSfcSetup('src/views/reviews/ReviewForm.vue', {
    '@/utils/api': { default: api },
    'vue-router': { useRoute: () => currentRoute, useRouter: () => ({ push: value => navigations.push(value), back() {} }) },
    '@element-plus/icons-vue': { Search: {} },
    'lodash-es': { debounce: callback => {
      const debounced = (...args) => { searchTask = () => callback(...args) }
      debounced.cancel = () => { searchTask = null }
      return debounced
    } },
  })
  t.after(h.dispose)
  h.state.formRef.value = { validate: async () => true, clearValidate() {} }
  return { ...h, route: currentRoute, calls, navigations, runSearch: () => searchTask?.() }
}
const writes = h => h.calls.filter(call => call.method === 'put' || call.method === 'post')

for (const failure of [false, true]) {
  test(`reused edit route ignores old detail ${failure ? 'failure' : 'success'} and reloads B`, async t => {
    const first = deferred()
    const h = await page(t, { get: (url, options, fallback) => url === '/reviews/reviews/1/' ? first.promise : fallback(url, options) })
    const mounting = h.mount()
    await flush()
    h.state.form.title = 'Old pending draft'
    h.route.params.id = '2'
    assert.equal(h.state.form.title, '')
    assert.equal(h.state.editScopeLoaded.value, false)
    await flush()
    assert.equal(h.state.form.title, 'Review 2')
    assert.deepEqual(plain(h.state.form.projects), [9])
    const messages = h.messages.length
    if (failure) first.reject(new Error('Old detail unavailable'))
    else first.resolve({ data: review(1) })
    await mounting
    assert.equal(h.state.form.title, 'Review 2')
    assert.deepEqual(plain(h.state.form.testcases), [20])
    assert.equal(h.state.editScopeWritable.value, true)
    assert.equal(h.messages.length, messages)
    assert.deepEqual(h.navigations, [])
  })
}

test('save disables the form while the current request is pending', async t => {
  const h = await page(t)
  const source = await readFile(new URL('../src/views/reviews/ReviewForm.vue', import.meta.url), 'utf8')
  assert.match(source, /:disabled="isReadOnly \\|\\| saving"/)
  assert.equal(h.state.saving.value, false)
})

test('edit-to-create resets selections, parent, pagination and write context', async t => {
  const h = await page(t)
  await h.mount()
  h.state.currentPage.value = 4
  h.state.testcaseSearchInDialog.value = 'old search'
  h.state.testcaseSelectorVisible.value = true
  h.route.params = {}
  assert.equal(h.state.form.title, '')
  assert.deepEqual(plain(h.state.form.projects), [])
  assert.deepEqual(plain(h.state.form.reviewers), [])
  assert.deepEqual(plain(h.state.selectedTestcases.value), [])
  assert.equal(h.state.currentPage.value, 1)
  assert.equal(h.state.testcaseSelectorVisible.value, false)
  assert.equal(h.state.canSaveReview.value, false)
  await flush()
  Object.assign(h.state.form, { title: 'New review', projects: [7], testcases: [31], reviewers: [8] })
  assert.equal(await h.state.saveReview(), true)
  assert.equal(writes(h).at(-1).method, 'post')
  assert.equal(writes(h).at(-1).url, '/reviews/reviews/')
})

test('old validation aborts on route change, including ID A to B and back to A', async t => {
  const validation = deferred()
  const h = await page(t)
  await h.mount()
  h.state.formRef.value.validate = () => validation.promise
  const pending = h.state.saveReview()
  assert.equal(h.state.saving.value, true)
  h.route.params.id = '2'
  h.route.params.id = '1'
  await flush()
  validation.resolve(true)
  assert.equal(await pending, false)
  assert.deepEqual(writes(h), [])
  assert.deepEqual(h.navigations, [])
})

test('a save snapshots its target and arrays before validation and blocks duplicate clicks', async t => {
  const validation = deferred()
  const h = await page(t)
  await h.mount()
  let validations = 0
  h.state.formRef.value.validate = () => { validations++; return validation.promise }
  const title = h.state.form.title
  const pending = h.state.saveReview()
  assert.equal(await h.state.saveReview(), false)
  assert.equal(validations, 1)
  h.state.form.title = 'Changed after click'
  h.state.form.reviewers.push(123)
  validation.resolve(true)
  assert.equal(await pending, true)
  assert.equal(writes(h).length, 1)
  assert.equal(writes(h)[0].url, '/reviews/reviews/1/')
  assert.equal(writes(h)[0].data.title, title)
  assert.deepEqual(writes(h)[0].data.reviewers, [8])
  assert.deepEqual(h.navigations, ['/ai-generation/reviews'])
})

for (const failure of [false, true]) {
  test(`late save ${failure ? 'failure' : 'success'} cannot navigate, notify or clear B's save`, async t => {
    const a = deferred(), b = deferred()
    const h = await page(t, { put: url => url.endsWith('/1/') ? a.promise : b.promise })
    await h.mount()
    const first = h.state.saveReview()
    await flush()
    assert.equal(writes(h)[0].url, '/reviews/reviews/1/')
    h.route.params.id = '2'
    await flush()
    h.state.form.title = 'B unsaved draft'
    const second = h.state.saveReview()
    await flush()
    const messages = h.messages.length
    if (failure) a.reject(Object.assign(new Error('Old save rejected'), { response: { data: { detail: 'Old validation' } } }))
    else a.resolve({ data: {} })
    assert.equal(await first, false)
    assert.equal(h.state.saving.value, true)
    assert.equal(h.state.form.title, 'B unsaved draft')
    assert.equal(h.messages.length, messages)
    assert.deepEqual(h.navigations, [])
    b.resolve({ data: {} })
    assert.equal(await second, true)
    assert.equal(h.state.saving.value, false)
    assert.deepEqual(h.navigations, ['/ai-generation/reviews'])
  })
}

for (const failure of [false, true]) {
  test(`old project options ${failure ? 'failure' : 'success'} cannot replace newer options or finish their loading`, async t => {
    const old = { cases: deferred(), reviewers: deferred(), templates: deferred() }
    const latest = { cases: deferred(), reviewers: deferred(), templates: deferred() }
    const h = await page(t, { route: { params: {}, query: {} }, get: (url, options, fallback) => {
      const project = String(options.params?.project ?? options.params?.projects ?? '')
      const source = project === '7' ? old : latest
      if (url === '/testcases/') return source.cases.promise
      if (url === '/reviews/reviews/eligible-reviewers/') return source.reviewers.promise
      if (url === '/reviews/review-templates/') return source.templates.promise
      return fallback(url, options)
    } })
    await h.mount()
    h.state.form.projects = [7]
    const earlier = h.state.onProjectChange([7])
    h.state.form.projects = [9]
    const current = h.state.onProjectChange([9])
    const messages = h.messages.length
    for (const [key, request] of Object.entries(old)) {
      if (failure) request.reject(new Error('Old options unavailable'))
      else request.resolve({ data: key === 'reviewers' ? [{ id: 8 }] : { results: key === 'templates' ? [template(11, 7)] : [{ id: 70 }], count: 1 } })
    }
    await earlier
    assert.equal(h.state.testcaseLoading.value, true)
    assert.equal(h.state.eligibleReviewersLoading.value, true)
    assert.equal(h.messages.length, messages)
    latest.cases.resolve({ data: { results: [{ id: 90 }], count: 1 } })
    latest.reviewers.resolve({ data: [{ id: 10 }] })
    latest.templates.resolve({ data: { results: [template(12, 9)], count: 1 } })
    await current
    assert.deepEqual(plain(h.state.testcases.value), [{ id: 90 }])
    assert.deepEqual(plain(h.state.projectUsers.value), [{ id: 10 }])
    assert.equal(h.state.templates.value[0].id, 12)
  })
}

test('an obsolete helper invocation cannot invalidate a current option request', async t => {
  const current = deferred()
  const h = await page(t, { route: { params: {}, query: {} }, get: (url, options, fallback) => url === '/testcases/' ? current.promise : fallback(url, options) })
  await h.mount()
  const pending = h.state.fetchTestcases([9])
  await h.state.fetchTestcases([7], -1)
  current.resolve({ data: { results: [{ id: 90 }], count: 1 } })
  await pending
  assert.deepEqual(plain(h.state.testcases.value), [{ id: 90 }])
  assert.equal(h.calls.filter(call => call.url === '/testcases/').length, 1)
})

test('old paginated project initialization cannot start another page or load an old record', async t => {
  const oldProjects = deferred()
  let projectLoads = 0
  const h = await page(t, { get: (url, options, fallback) => {
    if (url === '/projects/' && ++projectLoads === 1) return oldProjects.promise
    return fallback(url, options)
  } })
  const mounting = h.mount()
  await flush()
  h.route.params.id = '2'
  await flush()
  oldProjects.resolve({ data: { results: projects, count: 200, next: '?page=2' } })
  await mounting
  assert.equal(h.state.form.title, 'Review 2')
  assert.equal(projectLoads, 2)
  assert.equal(h.calls.some(call => call.url === '/reviews/reviews/1/'), false)
})

test('changing follow-up parent resets then reloads the linked new-round draft', async t => {
  const h = await page(t, { route: { params: {}, query: { parent_review: '42' } }, get: (url, options, fallback) => {
    if (url === '/reviews/reviews/42/') return { data: review(42, 7, { status: 'rejected' }) }
    if (url === '/reviews/reviews/43/') return { data: review(43, 9, { status: 'rejected' }) }
    return fallback(url, options)
  } })
  await h.mount()
  assert.equal(h.state.followUpParent.value.id, 42)
  h.route.query.parent_review = '43'
  assert.equal(h.state.followUpParent.value, null)
  assert.deepEqual(plain(h.state.form.testcases), [])
  await flush()
  assert.equal(h.state.followUpParent.value.id, 43)
  assert.deepEqual(plain(h.state.form.testcases), [430])
  assert.deepEqual(plain(h.state.form.reviewers), [10])
  assert.equal(await h.state.saveReview(), true)
  assert.equal(writes(h).at(-1).data.parent_review_id, 43)
  assert.deepEqual(h.navigations, ['/ai-generation/reviews/99'])
})

test('changing template query ignores an older template response', async t => {
  const old = deferred()
  const h = await page(t, { route: { params: {}, query: { template: '11' } }, get: (url, options, fallback) => url === '/reviews/review-templates/11/' ? old.promise : fallback(url, options) })
  const mounting = h.mount()
  await flush()
  h.route.query.template = '12'
  await flush()
  old.resolve({ data: template(11, 7) })
  await mounting
  assert.equal(h.state.form.template, 12)
  assert.deepEqual(plain(h.state.form.projects), [9])
  assert.deepEqual(plain(h.state.form.reviewers), [10])
})

test('late follow-up option completion preserves a deliberate reviewer selection', async t => {
  const cases = deferred()
  const h = await page(t, { route: { params: {}, query: { parent_review: '42' } }, get: (url, options, fallback) => {
    if (url === '/reviews/reviews/42/') return { data: review(42, 7, { status: 'rejected' }) }
    if (url === '/testcases/') return cases.promise
    return fallback(url, options)
  } })
  const mounting = h.mount()
  await flush()
  h.state.form.reviewers = [77]
  h.state.onReviewersChange()
  cases.resolve({ data: { results: [{ id: 420 }], count: 1 } })
  await mounting
  assert.deepEqual(plain(h.state.form.reviewers), [77])
})

test('readonly destination cannot inherit write authority from an old detail', async t => {
  const old = deferred()
  const h = await page(t, { get: (url, options, fallback) => {
    if (url === '/reviews/reviews/1/') return old.promise
    if (url === '/reviews/reviews/2/') return { data: review(2, 9, { projects: [{ ...projects[1], can_write: false }] }) }
    return fallback(url, options)
  } })
  const mounting = h.mount()
  await flush()
  h.route.params.id = '2'
  await flush()
  old.resolve({ data: review(1) })
  await mounting
  assert.equal(h.state.isReadOnly.value, true)
  assert.equal(await h.state.saveReview(), false)
  assert.deepEqual(writes(h), [])
})

for (const phase of ['validation', 'save']) {
  test(`unmount invalidates ${phase} completion and cancels queued search`, async t => {
    const wait = deferred()
    const h = await page(t, phase === 'save' ? { put: () => wait.promise } : {})
    await h.mount()
    if (phase === 'validation') h.state.formRef.value.validate = () => wait.promise
    const pending = h.state.saveReview()
    await flush()
    h.state.onTestcaseSearch()
    const requests = h.calls.length
    const messages = h.messages.length
    h.dispose()
    wait.resolve(phase === 'validation' ? true : { data: {} })
    assert.equal(await pending, false)
    h.runSearch()
    await h.state.fetchEligibleReviewers([7])
    assert.equal(h.calls.length, requests)
    assert.equal(h.messages.length, messages)
    assert.deepEqual(h.navigations, [])
    assert.equal(h.state.saving.value, false)
  })
}

test('failed or false current validation allows retry without issuing a write', async t => {
  const h = await page(t)
  await h.mount()
  h.state.formRef.value.validate = async () => false
  assert.equal(await h.state.saveReview(), false)
  assert.deepEqual(writes(h), [])
  assert.equal(h.state.saving.value, false)
  h.state.formRef.value.validate = async () => { throw new Error('Validation rejected') }
  assert.equal(await h.state.saveReview(), false)
  assert.deepEqual(writes(h), [])
  h.state.formRef.value.validate = async () => true
  assert.equal(await h.state.saveReview(), true)
  assert.equal(writes(h).length, 1)
})
