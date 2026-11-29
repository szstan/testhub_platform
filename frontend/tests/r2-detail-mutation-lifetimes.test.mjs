import assert from 'node:assert/strict'
import test from 'node:test'
import dayjs from 'dayjs'
import { nextTick, reactive } from 'vue'
import { deferred, loadSfcSetup } from './helpers/sfc-setup.mjs'

const settle = async () => {
  for (let index = 0; index < 8; index += 1) { await Promise.resolve(); await nextTick() }
}
const fixture = id => ({ id, title: `Case ${id}`, project: { id: 3, can_write: true } })
async function detail(t, { get, post } = {}) {
  const route = reactive({ params: { id: 1 } })
  const reads = []
  const writes = []
  class FormDataMock { append() {} }
  const h = await loadSfcSetup('src/views/testcases/TestCaseDetail.vue', {
    '@/utils/api': { default: {
      get: async (url, options) => {
        reads.push(url)
        if (get) return get(url, options)
        const match = url.match(/^\/testcases\/(\d+)\/$/)
        return { data: match ? fixture(Number(match[1])) : { count: 0, results: [] } }
      },
      post: async (url, payload) => { writes.push({ url, payload }); return post ? post(url, payload) : { data: {} } },
    } },
    'vue-router': { useRoute: () => route, useRouter: () => ({ push() {}, back() {} }) },
    dayjs: { default: dayjs },
  }, { FormData: FormDataMock })
  t.after(h.dispose)
  return { ...h, route, reads, writes }
}

for (const kind of ['comment', 'attachment']) {
  test(`switching cases resets a pending ${kind} and old completion cannot clear the new operation`, async t => {
    const first = deferred()
    const second = deferred()
    let calls = 0
    const h = await detail(t, { post: () => ++calls === 1 ? first.promise : second.promise })
    await h.mount()
    const run = () => kind === 'comment' ? h.state.submitComment() : h.state.uploadAttachment()
    const busy = () => kind === 'comment' ? h.state.commentSubmitting.value : h.state.attachmentUploading.value
    const fill = text => {
      if (kind === 'comment') h.state.commentContent.value = text
      else h.state.selectedAttachment.value = { name: `${text}.txt` }
    }
    fill('case1')
    const oldOperation = run()
    assert.equal(busy(), true)
    h.route.params.id = 2
    await settle()
    assert.equal(h.state.testcase.value.id, 2)
    assert.equal(busy(), false, 'the new case must not inherit the prior operation lock')

    fill('case2')
    const newOperation = run()
    assert.equal(busy(), true)
    first.resolve({ data: {} })
    await oldOperation
    assert.equal(busy(), true, 'the old completion cannot clear a newer operation lock')
    assert.equal(h.messages.length, 0, 'no success message from the previous case')
    second.resolve({ data: {} })
    await newOperation
    assert.equal(busy(), false)
    assert.equal(h.messages.length, 1)
    const suffix = kind === 'comment' ? 'comments' : 'attachments'
    assert.deepEqual(h.writes.map(row => row.url), [`/testcases/1/${suffix}/`, `/testcases/2/${suffix}/`])
  })
}

test('comment completion after detail unmount performs no message or follow-up request', async t => {
  const pending = deferred()
  const h = await detail(t, { post: () => pending.promise })
  await h.mount()
  h.state.commentContent.value = 'old page note'
  const saving = h.state.submitComment()
  const readsBefore = h.reads.length
  h.dispose()
  pending.resolve({ data: {} })
  await saving
  assert.equal(h.messages.length, 0)
  assert.equal(h.reads.length, readsBefore)
})

test('a same-turn route change cannot submit a draft from the prior case', async t => {
  const h = await detail(t)
  await h.mount()
  h.state.commentContent.value = 'case1 draft'
  h.route.params.id = 2
  await h.state.submitComment()
  assert.equal(h.writes.length, 0)
  await settle()
  assert.equal(h.state.testcase.value.id, 2)
})
