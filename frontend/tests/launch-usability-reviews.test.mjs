import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { reactive } from 'vue'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const instances = []
const writableProject = { id: 1, name: 'Writer project', can_write: true }
const readonlyProject = { id: 205, name: 'Reader project', can_write: false }
const reviewer = { id: 7, username: 'Reviewer' }
const comment = {
  id: 51, author: reviewer, content: 'Clarify the expected result', comment_type: 'general',
  is_resolved: false, created_at: '2026-11-29T12:00:00Z',
}
const review = {
  id: 22, title: 'Readable review', description: '', projects: [writableProject], testcases: [],
  creator: reviewer, status: 'pending', priority: 'medium', assignments: [], comments: [comment],
  template: null, deadline: null, created_at: '2026-11-29T12:00:00Z',
}
const readonlyReview = { ...review, projects: [readonlyProject] }
const writableTemplate = {
  id: 31, name: 'Writer template', description: '', project: [writableProject], checklist: [],
  default_reviewers: [], creator: reviewer, created_at: '2026-11-29T12:00:00Z',
}
const readonlyTemplate = { ...writableTemplate, id: 32, name: 'Reader template', project: [readonlyProject] }

test.afterEach(() => instances.splice(0).forEach(instance => instance.dispose()))

function paginatedProjects() {
  return Array.from({ length: 205 }, (_, index) => ({
    id: index + 1,
    name: `Project ${index + 1}`,
    can_write: index !== 204,
  }))
}

function makeApi(projectRows, calls = [], overrides = {}) {
  return {
    get: async (url, options = {}) => {
      calls.push(['get', url, plain(options.params || {})])
      if (url === '/projects/') {
        const { page = 1, page_size = 100 } = options.params || {}
        const start = (page - 1) * page_size
        const results = projectRows.slice(start, start + page_size)
        return { data: {
          count: projectRows.length,
          results,
          next: start + page_size < projectRows.length ? `?page=${page + 1}` : null,
        } }
      }
      if (url === '/reviews/reviews/eligible-reviewers/') return { data: [reviewer] }
      if (url === '/reviews/reviews/') return { data: { results: [readonlyReview], count: 1 } }
      if (url === '/reviews/review-templates/') return { data: { results: [writableTemplate, readonlyTemplate], count: 2 } }
      if (url === '/reviews/reviews/22/') return { data: review }
      return { data: {} }
    },
    post: async (...args) => { calls.push(['post', ...args]); return { data: { id: 88 } } },
    put: async (...args) => { calls.push(['put', ...args]); return { data: {} } },
    patch: async (...args) => { calls.push(['patch', ...args]); return { data: {} } },
    delete: async (...args) => { calls.push(['delete', ...args]); return { data: {} } },
    ...overrides,
  }
}

async function loadView(path, api, { route = {}, navigation = [] } = {}) {
  const instance = await loadSfcSetup(path, {
    '@/utils/api': { default: api },
    'vue-router': {
      useRoute: () => Object.keys(route).length ? route : { params: {}, query: {} },
      useRouter: () => ({ push: value => navigation.push(value), back() {} }),
    },
    'lodash-es': { debounce: callback => callback },
    '@/stores/user': {
      useUserStore: () => ({ user: reviewer, getSessionGeneration: () => 1 }),
    },
    '@element-plus/icons-vue': { Plus: {}, Delete: {}, Check: {}, Close: {}, QuestionFilled: {}, Search: {} },
    dayjs: { default: value => ({ format: () => value }) },
  })
  instances.push(instance)
  return instance
}

test('review and template project selectors load every readable project but expose current writers separately', async () => {
  const rows = paginatedProjects()
  const calls = []
  const api = makeApi(rows, calls)
  const reviewList = await loadView('src/views/reviews/ReviewList.vue', api)
  const reviewForm = await loadView('src/views/reviews/ReviewForm.vue', api)
  const templateList = await loadView('src/views/reviews/ReviewTemplateList.vue', api)

  await Promise.all([reviewList.mount(), reviewForm.mount(), templateList.mount()])

  for (const view of [reviewList, reviewForm, templateList]) {
    assert.equal(view.state.projects.value.length, 205)
    assert.equal(view.state.projects.value.at(-1).id, 205)
    assert.equal(view.state.writableProjects.value.some(project => project.id === 205), false)
    assert.equal(view.state.writableProjects.value.length, 204)
  }
  assert.deepEqual(calls.filter(call => call[1] === '/projects/').map(call => call[2].page).sort(), [1, 1, 1, 2, 2, 2, 3, 3, 3])
  assert.equal(templateList.state.templates.value.some(row => row.id === readonlyTemplate.id), true)
})

test('read-only users retain review reads but cannot open review or template write flows', async () => {
  const navigations = []
  const writes = []
  const rows = [readonlyProject]
  const api = makeApi(rows, [], {
    get: async (url, options = {}) => url === '/projects/'
      ? makeApi(rows).get(url, options)
      : url === '/reviews/reviews/'
        ? { data: { results: [readonlyReview], count: 1 } }
        : { data: { results: [readonlyTemplate], count: 1 } },
    post: async (...args) => { writes.push(['post', ...args]); return { data: {} } },
    put: async (...args) => { writes.push(['put', ...args]); return { data: {} } },
    delete: async (...args) => { writes.push(['delete', ...args]); return { data: {} } },
  })
  const reviewList = await loadView('src/views/reviews/ReviewList.vue', api, { navigation: navigations })
  const templateList = await loadView('src/views/reviews/ReviewTemplateList.vue', api, { navigation: navigations })
  await Promise.all([reviewList.mount(), templateList.mount()])

  reviewList.state.createReview()
  templateList.state.createTemplate()
  assert.deepEqual(navigations, [])
  assert.equal(templateList.state.templateDialogVisible.value, false)
  assert.equal(reviewList.state.reviews.value.length, 1)
  assert.equal(reviewList.state.canEdit(readonlyReview), false)
  assert.equal(reviewList.state.canDelete(readonlyReview), false)
  assert.equal(reviewList.state.editReview(readonlyReview.id), false)
  assert.equal(await reviewList.state.deleteReview(readonlyReview.id), false)
  assert.equal(templateList.state.templates.value.some(row => row.id === readonlyTemplate.id), true)
  assert.equal(templateList.state.canWriteTemplate(readonlyTemplate), false)
  assert.equal(await templateList.state.editTemplate(readonlyTemplate), false)
  assert.equal(await templateList.state.deleteTemplate(readonlyTemplate.id), false)
  templateList.state.useTemplate(readonlyTemplate)
  assert.deepEqual(navigations, [])
  templateList.state.templateFormRef.value = { validate: async () => true }
  templateList.state.templateForm.project = [readonlyProject.id]
  assert.equal(await templateList.state.saveTemplate(), false)
  reviewList.state.viewReview(readonlyReview.id)
  assert.deepEqual(plain(navigations), ['/ai-generation/reviews/22'])
  assert.deepEqual(writes, [])

  const editRoute = { params: { id: '22' }, query: {} }
  const editApi = makeApi(rows, [], {
    get: async (url, options = {}) => url === '/projects/'
      ? makeApi(rows).get(url, options)
      : url === '/reviews/reviews/22/'
        ? { data: readonlyReview }
        : url === '/reviews/reviews/'
          ? { data: { results: [readonlyReview], count: 1 } }
          : { data: { results: [], count: 0 } },
    put: async (...args) => { writes.push(['put', ...args]); return { data: {} } },
  })
  const reviewForm = await loadView('src/views/reviews/ReviewForm.vue', editApi, { route: editRoute })
  await reviewForm.mount()
  reviewForm.state.formRef.value = { validate: async () => true }

  assert.equal(reviewForm.state.isReadOnly.value, true)
  await reviewForm.state.saveReview()
  assert.equal(writes.length, 0)

  const createRoute = { params: {}, query: {} }
  const createForm = await loadView('src/views/reviews/ReviewForm.vue', editApi, { route: createRoute })
  await createForm.mount()
  createForm.state.formRef.value = { validate: async () => true }
  createForm.state.form.projects = [readonlyProject.id]
  assert.equal(createForm.state.canSaveReview.value, false)
  assert.equal(await createForm.state.saveReview(), false)
  assert.equal(writes.length, 0)

  const templateSource = await readFile(new URL('../src/views/reviews/ReviewTemplateList.vue', import.meta.url), 'utf8')
  const reviewFormSource = await readFile(new URL('../src/views/reviews/ReviewForm.vue', import.meta.url), 'utf8')
  assert.match(templateSource, /reviewTemplate\.readOnly/)
  assert.match(reviewFormSource, /reviewForm\.readOnly/)
})

test('review comment resolution uses the authorized PATCH and renders the resolution state', async () => {
  const calls = []
  const api = makeApi([writableProject], calls)
  const route = reactive({ params: { id: '22' } })
  const detail = await loadView('src/views/reviews/ReviewDetail.vue', api, { route })
  await detail.mount()

  assert.equal(detail.state.review.value.comments[0].is_resolved, false)
  await detail.state.toggleCommentResolution(detail.state.review.value.comments[0])
  assert.deepEqual(plain(calls.filter(call => call[0] === 'patch')), [[
    'patch', '/reviews/review-comments/51/', { is_resolved: true },
  ]])
  const source = await readFile(new URL('../src/views/reviews/ReviewDetail.vue', import.meta.url), 'utf8')
  assert.match(source, /comment\.is_resolved/)
  assert.match(source, /reviewDetail\.comment(Resolved|Unresolved)/)
})

test('late comment-resolution response cannot refresh a different loaded review scope', async () => {
  const patchRequest = deferred()
  let detailReads = 0
  const api = makeApi([writableProject], [], {
    get: async url => {
      if (url === '/reviews/reviews/22/' || url === '/reviews/reviews/23/') {
        detailReads += 1
        return { data: { ...review, id: Number(url.match(/\d+/)[0]) } }
      }
      return { data: { results: [], count: 0 } }
    },
    patch: async () => patchRequest.promise,
  })
  const route = reactive({ params: { id: '22' } })
  const detail = await loadView('src/views/reviews/ReviewDetail.vue', api, { route })
  await detail.mount()
  const resolving = detail.state.toggleCommentResolution(detail.state.review.value.comments[0])

  route.params.id = '23'
  await new Promise(resolve => setImmediate(resolve))
  const readsForTwoReviews = detailReads
  patchRequest.resolve({ data: {} })
  await resolving
  await new Promise(resolve => setImmediate(resolve))

  assert.equal(detail.state.review.value.id, 23)
  assert.equal(detailReads, readsForTwoReviews)
})
