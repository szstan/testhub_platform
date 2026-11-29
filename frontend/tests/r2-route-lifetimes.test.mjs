import assert from 'node:assert/strict'
import test from 'node:test'
import dayjs from 'dayjs'
import * as vue from 'vue'
import * as routing from 'vue-router'
import { deferred, loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const settle = async () => {
  for (let index = 0; index < 12; index += 1) {
    await Promise.resolve()
    await vue.nextTick()
  }
}
const caseData = id => ({
  id, title: `Case ${id} draft`, description: '', preconditions: '',
  steps: `Steps for ${id}`, expected_result: `Expected for ${id}`,
  priority: 'medium', test_type: 'functional', project: { id: 3, can_write: true }, versions: [],
})
const reviewData = id => ({
  id, title: `Round ${id}`, status: 'rejected', creator: { id: 1 },
  projects: [{ id: 3, can_write: true }],
  assignments: [{ reviewer: { id: 1 }, status: 'pending' }],
  testcases: [{ id: 31 }], comments: [], template: null,
  parent_review: id === 43 ? { id: 42 } : null,
  follow_up_reviews: id === 42 ? [{ id: 43 }] : [],
})
const makeStore = () => {
  const store = vue.reactive({ user: { id: 1 }, generation: 1 })
  store.getSessionGeneration = () => store.generation
  return store
}
async function loadPage(t, component, api, { route, store = makeStore(), imports = {} } = {}) {
  const navigation = []
  const h = await loadSfcSetup(`src/views/${component}`, {
    '@/utils/api': { default: api },
    'vue-router': { useRoute: () => route, useRouter: () => ({ push: path => navigation.push(path), back: () => navigation.push('back') }) },
    '@/stores/user': { useUserStore: () => store },
    '@element-plus/icons-vue': { Check: {}, Close: {}, QuestionFilled: {} },
    dayjs: { default: dayjs },
    ...imports,
  })
  t.after(h.dispose)
  return { ...h, navigation, store }
}
const caseApi = (overrides = {}) => ({
  get: async url => {
    const match = url.match(/^\/testcases\/(\d+)\/$/)
    return { data: match ? caseData(Number(match[1])) : [] }
  },
  put: async () => ({ data: {} }),
  ...overrides,
})

function createMemoryRenderer() {
  const node = (type, text = '') => ({ type, text, parent: null, children: [] })
  const renderer = vue.createRenderer({
    createElement: type => node(type), createText: text => node('text', text),
    createComment: text => node('comment', text),
    setText: (target, text) => { target.text = text },
    setElementText: (target, text) => { target.text = text }, patchProp() {},
    parentNode: target => target.parent,
    nextSibling: target => target.parent?.children[target.parent.children.indexOf(target) + 1] || null,
    insert(child, parent, anchor = null) {
      if (child.parent) child.parent.children.splice(child.parent.children.indexOf(child), 1)
      child.parent = parent
      const index = anchor ? parent.children.indexOf(anchor) : -1
      if (index < 0) parent.children.push(child)
      else parent.children.splice(index, 0, child)
    },
    remove(child) {
      if (child.parent) child.parent.children.splice(child.parent.children.indexOf(child), 1)
      child.parent = null
    },
  })
  return { renderer, root: node('root') }
}

test('real Vue Router history skip reloads a reused case editor before saving', async t => {
  const writes = []
  const store = makeStore()
  const h = await loadPage(t, 'testcases/TestCaseEdit.vue', caseApi({
    put: async (url, payload) => { writes.push({ url, payload: plain(payload) }); return { data: {} } },
  }), { imports: {
    vue,
    'vue-router': {
      useRoute: () => vue.getCurrentInstance() ? routing.useRoute() : { params: {} },
      useRouter: () => vue.getCurrentInstance() ? routing.useRouter() : { push() {}, back() {} },
    },
  }, store })
  let state
  let instances = 0
  const originalSetup = h.component.setup
  h.component.setup = (props, context) => { instances += 1; state = originalSetup(props, context); return state }
  h.component.render = () => null
  const router = routing.createRouter({
    history: routing.createMemoryHistory(),
    routes: [
      { path: '/ai-generation/testcases', component: { render: () => null } },
      { path: '/ai-generation/testcases/:id/edit', component: h.component },
      { path: '/ai-generation/testcases/:id', component: { render: () => null } },
    ],
  })
  const { renderer, root } = createMemoryRenderer()
  const app = renderer.createApp({ render: () => vue.h(routing.RouterView) })
  app.use(router)
  await router.push('/ai-generation/testcases/7/edit')
  await router.isReady()
  app.mount(root)
  t.after(() => app.unmount())
  await settle()
  assert.equal(state.form.title, 'Case 7 draft')
  await router.push('/ai-generation/testcases')
  await router.push('/ai-generation/testcases/8/edit')
  await settle()
  assert.equal(state.form.title, 'Case 8 draft')
  const historyNavigation = new Promise(resolve => {
    const stop = router.afterEach(() => { stop(); resolve() })
  })
  router.go(-2)
  await historyNavigation
  await settle()
  assert.equal(instances, 2, 'history navigation really reuses the edit component')
  assert.equal(router.currentRoute.value.params.id, '7')
  assert.equal(state.form.title, 'Case 7 draft', 'the earlier case must replace the last draft')
  state.formRef.value = { validate: async callback => callback(true) }
  await state.handleSubmit()
  assert.equal(writes.length, 1)
  assert.equal(writes[0].url, '/testcases/7/')
  assert.equal(writes[0].payload.title, 'Case 7 draft')
})

test('case route change invalidates a pending validation even after the next case loads', async t => {
  const route = vue.reactive({ params: { id: '7' } })
  const validation = deferred()
  const writes = []
  const h = await loadPage(t, 'testcases/TestCaseEdit.vue', caseApi({ put: async (...args) => writes.push(args) }), { route })
  await h.mount()
  h.state.formRef.value = { validate: async callback => { await validation.promise; return callback(true) } }
  const saving = h.state.handleSubmit()
  route.params.id = '8'
  await settle()
  validation.resolve()
  await saving
  assert.equal(writes.length, 0, 'validation for case7 must not save the now displayed case8')
  assert.equal(h.state.form.title, 'Case 8 draft')
})

test('late case and project-version responses cannot replace the current route or project', async t => {
  const route = vue.reactive({ params: { id: '7' } })
  const firstCase = deferred()
  const oldVersions = deferred()
  const h = await loadPage(t, 'testcases/TestCaseEdit.vue', caseApi({
    get: async url => {
      if (url === '/testcases/7/') return firstCase.promise
      if (url === '/testcases/8/') return { data: caseData(8) }
      if (url === '/versions/projects/4/versions/') return oldVersions.promise
      if (url === '/versions/projects/5/versions/') return { data: [{ id: 51 }] }
      return { data: [] }
    },
  }), { route })
  const loading = h.state.fetchTestCase()
  route.params.id = '8'
  await settle()
  firstCase.resolve({ data: caseData(7) })
  await loading
  assert.equal(h.state.form.title, 'Case 8 draft')
  h.state.form.project_id = 4
  h.state.onProjectChange(4)
  h.state.form.project_id = 5
  h.state.onProjectChange(5)
  await settle()
  oldVersions.resolve({ data: [{ id: 41 }] })
  await settle()
  assert.deepEqual(plain(h.state.projectVersions.value), [{ id: 51 }])
})

test('same-actor session replacement invalidates a pending case validation', async t => {
  const route = vue.reactive({ params: { id: '7' } })
  const validation = deferred()
  const writes = []
  const h = await loadPage(t, 'testcases/TestCaseEdit.vue', caseApi({ put: async (...args) => writes.push(args) }), { route })
  await h.mount()
  h.state.formRef.value = { validate: async callback => { await validation.promise; return callback(true) } }
  const saving = h.state.handleSubmit()
  h.store.generation += 1
  validation.resolve()
  await saving
  assert.equal(writes.length, 0)
})

test('case save completing after unmount neither navigates nor reports success', async t => {
  const pending = deferred()
  const route = vue.reactive({ params: { id: '7' } })
  const h = await loadPage(t, 'testcases/TestCaseEdit.vue', caseApi({ put: () => pending.promise }), { route })
  await h.mount()
  h.state.formRef.value = { validate: async callback => callback(true) }
  const saving = h.state.handleSubmit()
  await settle()
  h.dispose()
  pending.resolve({ data: {} })
  await saving
  assert.deepEqual(h.navigation, [])
  assert.equal(h.messages.length, 0)
})

test('review round navigation reloads details and clears old comment/review dialogs', async t => {
  const calls = []
  const route = vue.reactive({ params: { id: '42' } })
  const h = await loadPage(t, 'reviews/ReviewDetail.vue', {
    get: async url => { calls.push(url); return { data: reviewData(Number(url.match(/\/(\d+)\/$/)[1])) } },
  }, { route })
  await h.mount()
  h.state.showReviewDialog()
  h.state.showAddCommentDialog()
  h.state.commentForm.content = 'Old round comment'
  route.params.id = '43'
  await settle()
  assert.equal(h.state.review.value.id, 43)
  assert.deepEqual(calls, ['/reviews/reviews/42/', '/reviews/reviews/43/'])
  assert.equal(h.state.reviewDialogVisible.value, false)
  assert.equal(h.state.commentDialogVisible.value, false)
  assert.equal(h.state.commentForm.content, '')
})

test('late review detail success or failure is ignored after changing the round', async t => {
  for (const lateFailure of [false, true]) {
    const route = vue.reactive({ params: { id: '42' } })
    const first = deferred()
    const h = await loadPage(t, 'reviews/ReviewDetail.vue', {
      get: url => url.includes('/42/') ? first.promise : Promise.resolve({ data: reviewData(43) }),
    }, { route })
    const loading = h.state.fetchReview()
    route.params.id = '43'
    await settle()
    if (lateFailure) first.reject(new Error('old round unavailable'))
    else first.resolve({ data: reviewData(42) })
    await loading
    assert.equal(h.state.review.value.id, 43)
    assert.equal(h.messages.length, 0)
    assert.deepEqual(h.navigation, [])
  }
})

test('review comment completion from the prior round cannot reload or close the new dialog', async t => {
  const route = vue.reactive({ params: { id: '42' } })
  const pending = deferred()
  const calls = []
  const h = await loadPage(t, 'reviews/ReviewDetail.vue', {
    get: async url => { calls.push(url); return { data: reviewData(Number(url.match(/\/(\d+)\/$/)[1])) } },
    post: () => pending.promise,
  }, { route })
  await h.mount()
  h.state.showAddCommentDialog()
  h.state.commentForm.content = 'Round42 comment'
  const saving = h.state.addCommentSubmit()
  route.params.id = '43'
  await settle()
  h.state.showAddCommentDialog()
  h.state.commentForm.content = 'Round43 draft'
  pending.resolve({ data: {} })
  await saving
  assert.equal(h.state.review.value.id, 43)
  assert.equal(h.state.commentDialogVisible.value, true)
  assert.equal(h.state.commentForm.content, 'Round43 draft')
  assert.deepEqual(calls, ['/reviews/reviews/42/', '/reviews/reviews/43/'])
  assert.equal(h.messages.length, 0)
})

test('review actor change clears old writable review until a fresh authorized response arrives', async t => {
  const route = vue.reactive({ params: { id: '42' } })
  const pending = deferred()
  let reads = 0
  const h = await loadPage(t, 'reviews/ReviewDetail.vue', {
    get: async () => (++reads === 1 ? { data: reviewData(42) } : pending.promise),
  }, { route })
  await h.mount()
  h.state.showReviewDialog()
  h.store.user = { id: 2 }
  await settle()
  assert.equal(h.state.review.value, null)
  assert.equal(h.state.canComment.value, false)
  assert.equal(h.state.reviewDialogVisible.value, false)
  pending.resolve({ data: { ...reviewData(42), projects: [{ id: 3, can_write: false }] } })
  await settle()
  assert.equal(h.state.canComment.value, false)
})
