import assert from 'node:assert/strict'
import test from 'node:test'
import dayjs from 'dayjs'
import { readFile } from 'node:fs/promises'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const icons = Object.fromEntries(['Plus', 'Search', 'Delete', 'Check', 'Close', 'QuestionFilled'].map(name => [name, {}]))

async function loadReviewPage(t, path, api, { route = {}, user = { id: 1 } } = {}) {
  const navigation = []
  const h = await loadSfcSetup(path, {
    '@/utils/api': { default: api },
    'vue-router': {
      useRoute: () => route,
      useRouter: () => ({ push: value => navigation.push(value), back() {} })
    },
    '@/stores/user': { useUserStore: () => ({ user, getSessionGeneration: () => 1 }) },
    '@element-plus/icons-vue': icons,
    'lodash-es': { debounce: callback => callback },
    dayjs: { default: dayjs }
  })
  t.after(h.dispose)
  return { ...h, navigation }
}

const reviewResponse = (results = [], count = results.length) => ({ data: { results, count } })

test('review assignment choices use only reviewers eligible for every selected project', async t => {
  const calls = []
  const h = await loadReviewPage(t, 'src/views/reviews/ReviewForm.vue', {
    get: async (...args) => {
      calls.push(plain(args))
      return { data: [{ id: 8, username: 'reviewer' }] }
    }
  })

  await h.state.fetchEligibleReviewers([7, 9])

  assert.equal(calls[0][0], '/reviews/reviews/eligible-reviewers/')
  assert.deepEqual(calls[0][1].params, { projects: '7,9' })
  assert.deepEqual(plain(h.state.projectUsers.value), [{ id: 8, username: 'reviewer' }])
  assert.equal(calls.some(([url]) => url === '/auth/users/'), false)
})

test('rejected review creates a linked follow-up while leaving the original round unchanged', async t => {
  const parent = {
    id: 42,
    title: 'Original review',
    description: 'Original scope',
    status: 'rejected',
    priority: 'high',
    deadline: '2026-12-10T10:00:00Z',
    creator: { id: 1 },
    projects: [{ id: 7, name: 'Project 7', can_write: true }],
    testcases: [{ id: 31, title: 'Case 31' }],
    template: null,
    assignments: [{ reviewer: { id: 8 }, status: 'rejected' }]
  }
  const originalAssignments = plain(parent.assignments)
  const calls = []
  const api = {
    get: async (url, options) => {
      calls.push({ url, options: plain(options || {}) })
      if (url === '/projects/') return reviewResponse(parent.projects)
      if (url === '/reviews/reviews/42/') return { data: parent }
      if (url === '/reviews/reviews/eligible-reviewers/') return { data: [{ id: 8, username: 'reviewer' }] }
      if (url === '/testcases/') return reviewResponse(parent.testcases)
      if (url === '/reviews/review-templates/') return reviewResponse([])
      throw new Error(`Unexpected GET ${url}`)
    },
    post: async (url, data) => {
      calls.push({ url, data: plain(data) })
      return { data: { id: 43 } }
    }
  }
  const h = await loadReviewPage(t, 'src/views/reviews/ReviewForm.vue', api, {
    route: { params: {}, query: { parent_review: '42' } }
  })

  await h.mount()
  assert.deepEqual(plain(h.state.form.projects), [7])
  assert.deepEqual(plain(h.state.form.testcases), [31])
  assert.deepEqual(plain(h.state.form.reviewers), [8])
  assert.equal(h.state.followUpParent.value.id, 42)

  h.state.formRef.value = { validate: async () => true }
  await h.state.saveReview()

  const create = calls.find(call => call.url === '/reviews/reviews/' && call.data)
  assert.equal(create.data.parent_review_id, 42)
  assert.deepEqual(create.data.projects, [7])
  assert.deepEqual(create.data.testcases, [31])
  assert.deepEqual(create.data.reviewers, [8])
  assert.deepEqual(plain(parent.assignments), originalAssignments)
  assert.deepEqual(h.navigation.at(-1), '/ai-generation/reviews/43')
})

test('template edits preserve all project associations in the update payload', async t => {
  const calls = []
  const api = {
    get: async (...args) => {
      calls.push({ method: 'get', args: plain(args) })
      if (args[0] === '/projects/') return reviewResponse([
        { id: 3, name: 'Project 3', can_write: true },
        { id: 7, name: 'Project 7', can_write: true },
      ])
      if (args[0] === '/reviews/review-templates/') return reviewResponse([])
      return { data: [{ id: 8, username: 'reviewer' }] }
    },
    put: async (url, data) => calls.push({ method: 'put', url, data: plain(data) })
  }
  const h = await loadReviewPage(t, 'src/views/reviews/ReviewTemplateList.vue', api)
  await h.state.fetchProjects()

  await h.state.editTemplate({
    id: 12,
    name: 'Shared template',
    description: '',
    project: [{ id: 3, can_write: true }, { id: 7, can_write: true }],
    checklist: [],
    default_reviewers: [{ id: 8 }]
  })
  h.state.templateFormRef.value = { validate: async () => true }
  await h.state.saveTemplate()

  const update = calls.find(call => call.method === 'put')
  assert.deepEqual(update.data.project, [3, 7])
  assert.deepEqual(plain(h.state.templateForm.project), [3, 7])
  assert.deepEqual(plain(h.state.templateForm.default_reviewers), [8])
  assert.equal(calls.some(call => call.args?.[0] === '/auth/users/'), false)
})

test('review filters and page-size changes restart at page one and reviewers stay scoped', async t => {
  const calls = []
  const api = {
    get: async (url, options = {}) => {
      calls.push({ url, params: plain(options.params || {}) })
      if (url === '/reviews/reviews/eligible-reviewers/') return { data: [{ id: 8, username: 'reviewer' }] }
      if (url === '/reviews/reviews/') return reviewResponse([])
      return reviewResponse([])
    }
  }
  const h = await loadReviewPage(t, 'src/views/reviews/ReviewList.vue', api)
  h.state.pagination.page = 5
  h.state.filters.status = 'rejected'
  await h.state.applyFilters()
  assert.equal(calls.find(call => call.url === '/reviews/reviews/').params.page, 1)

  h.state.pagination.page = 4
  h.state.pagination.size = 10
  await h.state.onPageSizeChange()
  assert.equal(calls.filter(call => call.url === '/reviews/reviews/').at(-1).params.page, 1)

  h.state.filters.project = 7
  await h.state.onProjectFilterChange()
  const reviewerRequest = calls.find(call => call.url === '/reviews/reviews/eligible-reviewers/')
  assert.deepEqual(reviewerRequest.params, { projects: '7' })
  assert.equal(calls.some(call => call.url === '/auth/users/'), false)
})

test('deleting a review on a now-empty last page clamps to the new last page', async t => {
  const calls = []
  const api = {
    get: async (url, options) => {
      calls.push({ url, params: plain(options.params || {}) })
      return reviewResponse([], 40)
    },
    delete: async url => { calls.push({ url, method: 'delete' }); return { data: {} } }
  }
  const h = await loadReviewPage(t, 'src/views/reviews/ReviewList.vue', api)
  h.state.pagination.page = 3
  h.state.pagination.size = 20
  h.state.pagination.total = 41

  assert.equal(await h.state.deleteReview(19), false)
  assert.equal(calls.length, 0, 'an unloaded review cannot authorize deletion')
  h.state.reviews.value = [{
    id: 19, status: 'pending', creator: { id: 1 },
    projects: [{ id: 7, can_write: true }],
  }]
  await h.state.deleteReview(19)

  assert.equal(h.state.pagination.page, 2)
  assert.equal(calls.at(-1).params.page, 2)
})

test('review detail gates write actions and requires a linked case for testcase comments', async t => {
  const calls = []
  const detail = {
    id: 42,
    status: 'rejected',
    creator: { id: 1 },
    projects: [{ id: 7, can_write: false }],
    assignments: [{ reviewer: { id: 1 }, status: 'pending' }],
    testcases: [{ id: 31, title: 'Case 31' }],
    comments: []
  }
  const api = {
    get: async () => ({ data: detail }),
    post: async (...args) => calls.push(plain(args))
  }
  const h = await loadReviewPage(t, 'src/views/reviews/ReviewDetail.vue', api, {
    route: { params: { id: 42 }, query: {} }
  })
  await h.state.fetchReview()

  assert.equal(h.state.canEdit.value, false)
  assert.equal(h.state.canReview.value, false)
  assert.equal(h.state.canComment.value, false)
  h.state.commentForm.comment_type = 'testcase'
  h.state.commentForm.content = 'Needs correction'
  await h.state.addCommentSubmit()
  assert.equal(calls.length, 0)

  h.state.review.value.projects[0].can_write = true
  h.state.commentForm.testcase = ''
  await h.state.addCommentSubmit()
  assert.equal(calls.length, 0)
  assert.equal(h.messages.at(-1).text, 'reviewDetail.testcaseRequired')

  h.state.commentForm.testcase = 31
  await h.state.addCommentSubmit()
  assert.equal(calls[0][0], '/reviews/review-comments/')
  assert.equal(calls[0][1].testcase, 31)
})

test('review detail links follow-up rounds and only exposes comment controls behind canComment', async t => {
  const source = await readFile(new URL('../src/views/reviews/ReviewDetail.vue', import.meta.url), 'utf8')
  const calls = []
  const detail = {
    id: 42,
    status: 'rejected',
    creator: { id: 1 },
    projects: [{ id: 7, can_write: true }],
    assignments: [],
    testcases: [],
    comments: [],
    parent_review: { id: 30, title: 'Earlier round' },
    follow_up_reviews: []
  }
  const h = await loadReviewPage(t, 'src/views/reviews/ReviewDetail.vue', {
    get: async () => ({ data: detail })
  }, { route: { params: { id: 42 }, query: {} } })
  await h.state.fetchReview()

  assert.equal(h.state.canCreateFollowUp.value, true)
  h.state.createFollowUpReview()
  assert.deepEqual(plain(h.navigation.at(-1)), {
    path: '/ai-generation/reviews/create',
    query: { parent_review: '42' }
  })
  assert.match(source, /v-if="canComment"/)
  assert.match(source, /review\.parent_review/)
  assert.match(source, /review\.follow_up_reviews/)
  assert.equal(calls.length, 0)
})
