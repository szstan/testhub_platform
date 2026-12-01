import assert from 'node:assert/strict'
import test from 'node:test'
import dayjs from 'dayjs'
import { readFile } from 'node:fs/promises'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const icons = Object.fromEntries(['Plus', 'Search', 'Delete', 'Check', 'Close', 'QuestionFilled', 'Edit', 'List', 'Refresh', 'Sort'].map(name => [name, {}]))

async function reviewForm(t, api) {
  const h = await loadSfcSetup('src/views/reviews/ReviewForm.vue', {
    '@/utils/api': { default: api },
    'vue-router': { useRoute: () => ({ params: {}, query: {} }), useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': icons,
    'lodash-es': { debounce: fn => fn }
  })
  t.after(h.dispose)
  return h
}

async function reviewList(t, api) {
  const h = await loadSfcSetup('src/views/reviews/ReviewList.vue', {
    '@/utils/api': { default: api },
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': icons,
    dayjs: { default: dayjs },
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 } }) }
  })
  t.after(h.dispose)
  return h
}

async function suiteList(t, api, suiteApi) {
  const h = await loadSfcSetup('src/views/testsuites/TestSuiteList.vue', {
    '@/utils/api': { default: api },
    '@/utils/api-test-case-pagination.mjs': { fetchAllApiPages: async () => [] },
    '@/api/test-suites': suiteApi,
    '@element-plus/icons-vue': icons,
    dayjs: { default: dayjs }
  })
  t.after(h.dispose)
  return h
}

test('review assignment choices use the project-scoped eligible-reviewer endpoint', async t => {
  const calls = []
  const api = { get: async (...args) => { calls.push(plain(args)); return { data: [{ id: 4, username: 'member' }] } } }
  const h = await reviewForm(t, api)

  await h.state.fetchEligibleReviewers([7, 8])

  assert.equal(calls[0][0], '/reviews/reviews/eligible-reviewers/')
  assert.deepEqual(calls[0][1].params.projects, '7,8')
  assert.deepEqual(plain(h.state.projectUsers.value).map(user => user.id), [4])
})

test('review filters reset an old page before fetching the narrower result set', async t => {
  const calls = []
  const api = { get: async (url, options) => { calls.push({ url, params: plain(options.params) }); return { data: { results: [], count: 0 } } } }
  const h = await reviewList(t, api)
  h.state.pagination.page = 5
  h.state.filters.status = 'rejected'

  await h.state.applyFilters()

  assert.equal(calls[0].params.page, 1)
  assert.equal(calls[0].params.status, 'rejected')
})

test('suite filters reset an old page before fetching', async t => {
  const calls = []
  const api = { get: async () => ({ data: { results: [], count: 0 } }) }
  const suiteApi = {
    addTestSuiteCases: async () => {}, createTestSuite: async () => {}, deleteTestSuite: async () => {},
    listTestSuiteCases: async () => ({ data: [] }),
    listTestSuites: async params => { calls.push(plain(params)); return { data: { results: [], count: 0 } } },
    removeTestSuiteCase: async () => {}, reorderTestSuiteCases: async () => {}, updateTestSuite: async () => {}
  }
  const h = await suiteList(t, api, suiteApi)
  h.state.currentPage.value = 4
  h.state.projectFilter.value = 9

  await h.state.applyFilters()

  assert.equal(calls[0].page, 1)
  assert.equal(calls[0].project, 9)
})

test('template edit preserves all associated project IDs', async t => {
  const h = await loadSfcSetup('src/views/reviews/ReviewTemplateList.vue', {
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': icons,
    dayjs: { default: dayjs }
  })
  t.after(h.dispose)

  await h.state.editTemplate({
    id: 12, name: 'Multi-project', description: '',
    project: [{ id: 3, can_write: true }, { id: 7, can_write: true }], checklist: [], default_reviewers: []
  })

  assert.deepEqual(plain(h.state.templateForm.project), [3, 7])
})

test('saving edited case sends plain newlines without expanding stored length', async t => {
  let payload
  const api = {
    get: async path => ({ data: path === '/testcases/2/' ? {
      id: 2, title: 'Case to edit', project: { id: 7, can_write: true },
      priority: 'medium', test_type: 'functional', versions: []
    } : [] }),
    put: async (_url, data) => { payload = plain(data) }
  }
  const h = await loadSfcSetup('src/views/testcases/TestCaseEdit.vue', {
    '@/utils/api': { default: api },
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, getSessionGeneration: () => 1 }) },
    'vue-router': { useRoute: () => ({ params: { id: 2 } }), useRouter: () => ({ push() {}, back() {} }) }
  })
  t.after(h.dispose)
  await h.state.fetchTestCase()
  h.state.form.steps = 'line one\nline two'
  h.state.form.preconditions = 'before\nafter'
  h.state.form.expected_result = 'first\nsecond'
  h.state.formRef.value = { validate: async callback => callback(true) }

  await h.state.handleSubmit()

  assert.equal(payload.steps, 'line one\nline two')
  assert.equal(payload.preconditions, 'before\nafter')
  assert.equal(payload.expected_result, 'first\nsecond')
})

test('testcase review comments cannot be submitted without selecting a case', async t => {
  const calls = []
  const api = { post: async (...args) => { calls.push(args); return { data: {} } } }
  const h = await loadSfcSetup('src/views/reviews/ReviewDetail.vue', {
    '@/utils/api': { default: api },
    'vue-router': { useRoute: () => ({ params: { id: 1 } }), useRouter: () => ({ push() {} }) },
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, getSessionGeneration: () => 1 }) },
    '@element-plus/icons-vue': icons,
    dayjs: { default: dayjs }
  })
  t.after(h.dispose)
  h.state.review.value = { id: 1, projects: [], comments: [], testcases: [] }
  h.state.commentForm.comment_type = 'testcase'
  h.state.commentForm.testcase = ''
  h.state.commentForm.content = 'Comment text'

  await h.state.addCommentSubmit()

  assert.equal(calls.length, 0)
  assert.equal(h.messages.at(-1).type, 'warning')
})

test('detail pages gate write actions on project capability and show case workflows', async () => {
  const testcaseList = await readFile(new URL('../src/views/testcases/TestCaseList.vue', import.meta.url), 'utf8')
  const testcaseDetail = await readFile(new URL('../src/views/testcases/TestCaseDetail.vue', import.meta.url), 'utf8')
  const suiteList = await readFile(new URL('../src/views/testsuites/TestSuiteList.vue', import.meta.url), 'utf8')
  const reviewDetail = await readFile(new URL('../src/views/reviews/ReviewDetail.vue', import.meta.url), 'utf8')
  assert.match(testcaseList, /:selectable=".*can_write/s)
  assert.match(testcaseList, /v-if="row\.project\?\.can_write"/)
  assert.match(testcaseDetail, /v-if="canWrite"/)
  assert.match(testcaseDetail, /testcase-revisions/)
  assert.match(testcaseDetail, /attachments/)
  assert.match(suiteList, /v-if="row\.project\?\.can_write"/)
  assert.match(reviewDetail, /v-if="canComment"/)
})
