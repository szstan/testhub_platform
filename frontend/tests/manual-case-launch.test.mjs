import assert from 'node:assert/strict'
import test from 'node:test'
import dayjs from 'dayjs'
import { readFile } from 'node:fs/promises'
import { fetchAllApiPages } from '../src/utils/api-test-case-pagination.mjs'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const icons = Object.fromEntries(['Delete', 'Edit', 'List', 'Plus', 'Refresh', 'Search', 'Sort'].map(name => [name, {}]))

async function testcaseEdit(t, api, router = { push() {}, back() {} }) {
  const h = await loadSfcSetup('src/views/testcases/TestCaseEdit.vue', {
    '@/utils/api': { default: api },
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, getSessionGeneration: () => 1 }) },
    'vue-router': { useRoute: () => ({ params: { id: 7 } }), useRouter: () => router }
  })
  t.after(h.dispose)
  return h
}

async function testcaseDetail(t, api, globals = {}) {
  const h = await loadSfcSetup('src/views/testcases/TestCaseDetail.vue', {
    '@/utils/api': { default: api },
    '@/utils/api-test-case-pagination.mjs': { fetchAllApiPages },
    'vue-router': {
      useRoute: () => ({ params: { id: 7 } }),
      useRouter: () => ({ push() {}, back() {} })
    },
    dayjs: { default: dayjs }
  }, globals)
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

const testcase = (canWrite) => ({
  id: 7,
  title: 'Manual case',
  description: '',
  preconditions: '',
  steps: 'first step\nsecond step',
  expected_result: 'expected',
  priority: 'medium',
  test_type: 'functional',
  project: { id: 3, name: 'Project', can_write: canWrite },
  versions: [],
  author: { username: 'author' },
  created_at: '2026-11-29T00:00:00Z'
})

test('case edits preserve plain newlines and literal markup through load and save', async t => {
  let payload
  const api = {
    get: async url => {
      if (url.startsWith('/versions/')) return { data: [] }
      return { data: {
        ...testcase(true),
        preconditions: 'before<br>after',
        steps: 'step one\nstep two',
        expected_result: 'first<br/>second'
      } }
    },
    put: async (_url, data) => { payload = plain(data) }
  }
  const h = await testcaseEdit(t, api)
  await h.state.fetchTestCase()
  assert.equal(h.state.form.preconditions, 'before<br>after')
  assert.equal(h.state.form.steps, 'step one\nstep two')
  assert.equal(h.state.form.expected_result, 'first<br/>second')

  h.state.formRef.value = { validate: async callback => callback(true) }
  await h.state.handleSubmit()

  assert.equal(payload.preconditions, 'before<br>after')
  assert.equal(payload.steps, 'step one\nstep two')
  assert.equal(payload.expected_result, 'first<br/>second')
  assert.ok(payload.steps.length <= 1000)
})

test('case detail exposes readable history and comments, gates writes, and downloads through the authorized endpoint', async t => {
  const calls = []
  const downloadLinks = []
  const api = {
    get: async (url, options = {}) => {
      calls.push({ method: 'get', url, options: plain(options) })
      if (url === '/testcases/7/') return { data: testcase(false) }
      if (url === '/executions/testcase-revisions/') {
        return { data: { results: [{
          id: 11, revision: 2, snapshot: { steps: 'before\nafter' },
          changed_by: { username: 'editor' }, created_at: '2026-11-28T12:00:00Z'
        }], count: 1, next: null } }
      }
      if (url === '/testcases/7/comments/') {
        return { data: { results: [{ id: 12, content: 'Existing note', author: { username: 'writer' }, created_at: '2026-11-28T12:00:00Z' }], count: 1, next: null } }
      }
      if (url === '/testcases/7/attachments/') return { data: [{ id: 13, name: 'proof.txt', uploaded_by: { username: 'writer' }, uploaded_at: '2026-11-28T12:00:00Z' }] }
      if (url.endsWith('/download/')) return { data: { type: 'blob' } }
      throw new Error(`Unexpected GET ${url}`)
    },
    post: async (...args) => { calls.push({ method: 'post', args }); return { data: {} } }
  }
  const globals = {
    window: { URL: { createObjectURL: () => 'blob:attachment', revokeObjectURL() {} } },
    document: {
      createElement: () => {
        const link = { click() { downloadLinks.push({ href: this.href, download: this.download }) } }
        return link
      },
      body: { appendChild() {}, removeChild() {} }
    }
  }
  const h = await testcaseDetail(t, api, globals)
  await h.state.fetchTestCase()

  assert.equal(h.state.canWrite.value, false)
  assert.equal(h.state.revisions.value[0].revision, 2)
  assert.equal(h.state.comments.value[0].content, 'Existing note')
  assert.equal(h.state.attachments.value[0].name, 'proof.txt')
  assert.equal(calls.find(call => call.url === '/executions/testcase-revisions/').options.params.test_case, 7)

  h.state.commentContent.value = 'not allowed'
  h.state.selectedAttachment.value = { name: 'not-allowed.txt' }
  await h.state.submitComment()
  await h.state.uploadAttachment()
  await h.state.downloadAttachment({ id: 13, name: '../proof.txt' })

  assert.equal(calls.filter(call => call.method === 'post').length, 0)
  assert.deepEqual(downloadLinks, [{ href: 'blob:attachment', download: 'proof.txt' }])
  const downloadCall = calls.find(call => call.url.endsWith('/attachments/13/download/'))
  assert.equal(downloadCall.options.responseType, 'blob')

  const detailSource = await readFile(new URL('../src/views/testcases/TestCaseDetail.vue', import.meta.url), 'utf8')
  const listSource = await readFile(new URL('../src/views/testcases/TestCaseList.vue', import.meta.url), 'utf8')
  const suiteSource = await readFile(new URL('../src/views/testsuites/TestSuiteList.vue', import.meta.url), 'utf8')
  assert.match(detailSource, /v-if="canWrite"/)
  assert.match(detailSource, /testcase-revisions/)
  assert.match(detailSource, /:responseType: 'blob'|responseType: 'blob'/)
  assert.match(detailSource, /v-else-if="comments\.length === 0"/)
  assert.match(detailSource, /v-else-if="attachments\.length === 0"/)
  assert.match(listSource, /:selectable="canSelectCase"/)
  assert.match(listSource, /v-if="row\.project\?\.can_write"/)
  assert.match(suiteSource, /v-if="row\.project\?\.can_write"/)
})

test('writers can add case comments and upload an attachment', async t => {
  const calls = []
  let comments = []
  let attachments = []
  class FormDataMock {
    fields = []
    append(name, value) { this.fields.push([name, value]) }
  }
  const comment = { id: 21, content: 'A note', author: { username: 'writer' }, created_at: '2026-11-29T00:00:00Z' }
  const attachment = { id: 22, name: 'evidence.txt', uploaded_by: { username: 'writer' }, uploaded_at: '2026-11-29T00:00:00Z' }
  const api = {
    get: async url => {
      if (url === '/testcases/7/') return { data: testcase(true) }
      if (url === '/executions/testcase-revisions/') return { data: { results: [], count: 0, next: null } }
      if (url === '/testcases/7/comments/') return { data: { results: comments, count: comments.length, next: null } }
      if (url === '/testcases/7/attachments/') return { data: attachments }
      throw new Error(`Unexpected GET ${url}`)
    },
    post: async (url, data, options) => {
      calls.push({ url, data, options })
      if (url.endsWith('/comments/')) {
        comments = [comment]
        return { data: comment }
      }
      attachments = [attachment]
      return { data: attachment }
    }
  }
  const h = await testcaseDetail(t, api, { FormData: FormDataMock })
  await h.state.fetchTestCase()

  h.state.commentContent.value = '  A note  '
  await h.state.submitComment()
  const file = { name: 'evidence.txt', size: 1 }
  h.state.handleAttachmentChange({ raw: file })
  h.state.attachmentUploadRef.value = { clearFiles() {} }
  await h.state.uploadAttachment()

  assert.equal(calls[0].url, '/testcases/7/comments/')
  assert.equal(calls[0].data.content, 'A note')
  assert.equal(h.state.comments.value[0].id, 21)
  assert.equal(calls[1].url, '/testcases/7/attachments/')
  assert.deepEqual(calls[1].data.fields, [['file', file], ['name', 'evidence.txt']])
  assert.equal(calls[1].options.headers['Content-Type'], 'multipart/form-data')
  assert.equal(h.state.attachments.value[0].id, 22)
})

test('read-only users get a detail route instead of the edit form', async t => {
  const pushes = []
  const api = { get: async () => ({ data: testcase(false) }), put: async () => assert.fail('read-only case must not be submitted') }
  const h = await testcaseEdit(t, api, { push: path => pushes.push(path), back() {} })
  await h.state.fetchTestCase()
  h.state.formRef.value = { validate: async callback => callback(true) }
  await h.state.handleSubmit()

  assert.equal(h.state.loading.value, false)
  assert.equal(h.state.canWrite.value, false)
  assert.equal(pushes.length, 0)
})

test('suite filters reset to page one and a deleted last-page row recovers from a stale page', async t => {
  const calls = []
  const suiteApi = {
    addTestSuiteCases: async () => {},
    createTestSuite: async () => {},
    deleteTestSuite: async () => {},
    listTestSuiteCases: async () => ({ data: [] }),
    listTestSuites: async params => {
      calls.push(plain(params))
      if (params.page === 5) throw { response: { status: 404 } }
      return { data: { results: [], count: 0 } }
    },
    removeTestSuiteCase: async () => {},
    reorderTestSuiteCases: async () => {},
    updateTestSuite: async () => {}
  }
  const h = await suiteList(t, { get: async () => ({ data: [] }) }, suiteApi)
  h.state.currentPage.value = 4
  h.state.searchText.value = 'checkout'
  await h.state.applyFilters()
  assert.equal(calls[0].page, 1)
  assert.equal(calls[0].search, 'checkout')

  calls.length = 0
  h.state.currentPage.value = 5
  await h.state.deleteSuite({ id: 3 })
  assert.deepEqual(calls.map(params => params.page), [5, 1])
  assert.equal(h.state.currentPage.value, 1)
})

test('case detail keeps nested workflow failures visible instead of rendering false empty states', async t => {
  const api = {
    get: async url => {
      if (url === '/testcases/7/') return { data: testcase(false) }
      throw new Error(`Unavailable: ${url}`)
    }
  }
  const h = await testcaseDetail(t, api)
  await h.state.fetchTestCase()

  assert.equal(h.state.detailError.value, false)
  assert.equal(h.state.revisionsError.value, true)
  assert.equal(h.state.commentsError.value, true)
  assert.equal(h.state.attachmentsError.value, true)
  assert.deepEqual(plain(h.state.revisions.value), [])
  assert.deepEqual(plain(h.state.comments.value), [])
  assert.deepEqual(plain(h.state.attachments.value), [])
})
