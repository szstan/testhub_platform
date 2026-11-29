import assert from 'node:assert/strict'
import test from 'node:test'
import { reactive, nextTick } from 'vue'
import dayjs from 'dayjs'
import { loadSfcSetup, deferred } from './helpers/sfc-setup.mjs'

const form = () => ({ validate: async () => true, clearValidate() {} })
const account = () => reactive({ user: { id: 1, username: 'owner', email: 'before@example.test', first_name: 'Before' }, isAdmin: false, getSessionGeneration: () => 0, clearSession() { this.user = null } })
const projectData = overrides => ({ id: 11, name: 'Project', owner: { id: 1 }, members: [], environments: [], can_manage: true, can_write: true, ...overrides })
const shared = store => ({ '@/stores/user': { useUserStore: () => store }, dayjs: { default: dayjs }, '@element-plus/icons-vue': { ArrowLeft: {} } })

test('profile draft is isolated and submitted snapshot survives later edits', async t => {
  const store = account()
  const gate = deferred()
  const calls = []
  const h = await loadSfcSetup('src/views/profile/UserProfile.vue', {
    ...shared(store),
    '@/utils/api': { default: { patch: async (...args) => { calls.push(args); return gate.promise } } },
    'vue-router': { useRouter: () => ({ replace() {} }) }
  })
  t.after(h.dispose)
  h.state.profileFormRef.value = form()
  h.state.profileForm.email = 'saved@example.test'
  assert.equal(store.user.email, 'before@example.test')
  const saving = h.state.saveProfile()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(h.state.savingProfile.value, true)
  h.state.profileForm.email = 'typed-later@example.test'
  gate.resolve({ data: { id: 1, email: 'saved@example.test' } })
  assert.equal(await saving, true)
  assert.equal(calls[0][0], '/auth/profile/')
  assert.equal(calls[0][1].email, 'saved@example.test')
  assert.equal(store.user.email, 'saved@example.test')
  assert.equal(h.state.profileForm.email, 'typed-later@example.test')
})

test('profile failure retains editable draft and reports error', async t => {
  const store = account()
  const h = await loadSfcSetup('src/views/profile/UserProfile.vue', { ...shared(store), '@/utils/api': { default: { patch: async () => { throw { response: { data: { email: ['Invalid address'] } } } } } }, 'vue-router': { useRouter: () => ({ replace() {} }) } })
  t.after(h.dispose)
  h.state.profileFormRef.value = form()
  h.state.profileForm.email = 'draft@example.test'
  assert.equal(await h.state.saveProfile(), false)
  assert.equal(store.user.email, 'before@example.test')
  assert.equal(h.state.profileForm.email, 'draft@example.test')
  assert.equal(h.messages.at(-1).text, 'Invalid address')
})

test('password change validates confirmation then clears password and signs out after ACK', async t => {
  const store = account()
  const calls = []
  const paths = []
  const h = await loadSfcSetup('src/views/profile/UserProfile.vue', { ...shared(store), '@/utils/api': { default: { post: async (...args) => { calls.push(args); return { data: {} } } } }, 'vue-router': { useRouter: () => ({ replace: async path => paths.push(path) }) } })
  t.after(h.dispose)
  h.state.passwordFormRef.value = form()
  Object.assign(h.state.passwordForm, { current_password: 'old-password', new_password: 'new-password', new_password_confirm: 'different' })
  assert.equal(await h.state.changePassword(), false)
  assert.equal(calls.length, 0)
  h.state.passwordForm.new_password_confirm = 'new-password'
  assert.equal(await h.state.changePassword(), true)
  assert.equal(calls[0][0], '/auth/change-password/')
  assert.equal(calls[0][1].current_password, 'old-password')
  assert.equal(store.user, null)
  assert.equal(h.state.passwordForm.new_password, '')
  assert.deepEqual(paths, ['/login'])
})

test('stale profile ACK cannot replace a switched account', async t => {
  const store = account()
  const gate = deferred()
  const h = await loadSfcSetup('src/views/profile/UserProfile.vue', { ...shared(store), '@/utils/api': { default: { patch: async () => gate.promise } }, 'vue-router': { useRouter: () => ({ replace() {} }) } })
  t.after(h.dispose)
  h.state.profileFormRef.value = form()
  const saving = h.state.saveProfile()
  await new Promise(resolve => setImmediate(resolve))
  store.user = { id: 2, username: 'other', email: 'other@example.test' }
  await nextTick()
  gate.resolve({ data: { id: 1, email: 'old-ack@example.test' } })
  assert.equal(await saving, false)
  assert.equal(store.user.id, 2)
  assert.equal(h.state.profileForm.email, 'other@example.test')
})

test('account switch during async profile validation aborts before any submission', async t => {
  const store = account()
  const gate = deferred()
  const calls = []
  const h = await loadSfcSetup('src/views/profile/UserProfile.vue', { ...shared(store), '@/utils/api': { default: { patch: async (...args) => calls.push(args) } }, 'vue-router': { useRouter: () => ({ replace() {} }) } })
  t.after(h.dispose)
  h.state.profileFormRef.value = { validate: () => gate.promise }
  const saving = h.state.saveProfile()
  store.user = { id: 2, email: 'second@example.test' }
  await nextTick()
  gate.resolve(true)
  assert.equal(await saving, false)
  assert.equal(calls.length, 0)
  assert.equal(h.state.savingProfile.value, false)
})

async function projectHarness(store, api) {
  const h = await loadSfcSetup('src/views/projects/ProjectDetail.vue', { ...shared(store), '@/utils/api': { default: { get: async () => ({ data: projectData() }), ...api } }, 'vue-router': { useRoute: () => ({ params: { id: 11 } }) } })
  await h.state.fetchProject()
  h.state.memberFormRef.value = form()
  h.state.environmentFormRef.value = form()
  return h
}

test('project add-member control opens form and submits validated account/role', async t => {
  const calls = []
  const h = await projectHarness(account(), { post: async (url, data) => { calls.push([url, data]); return { data: { id: 50, user: { id: 2, username: data.username }, role: data.role } } } })
  t.after(h.dispose)
  assert.equal(h.state.openMemberDialog(), true)
  assert.equal(h.state.showAddMemberDialog.value, true)
  h.state.memberForm.username = ' teammate '
  assert.equal(await h.state.submitMember(), true)
  assert.equal(calls[0][0], '/projects/11/members/add/')
  assert.equal(calls[0][1].username, 'teammate')
  assert.equal(calls[0][1].role, 'tester')
  assert.equal(h.state.project.value.members.length, 1)
  assert.equal(h.state.showAddMemberDialog.value, false)
})

test('project member errors leave form open and viewers cannot submit writes', async t => {
  const h = await projectHarness(account(), { post: async () => { throw { response: { data: { username: ['Already a member'] } } } } })
  t.after(h.dispose)
  h.state.openMemberDialog(); h.state.memberForm.username = 'member'
  assert.equal(await h.state.submitMember(), false)
  assert.equal(h.state.showAddMemberDialog.value, true)
  assert.equal(h.state.memberForm.username, 'member')
  assert.equal(h.messages.at(-1).text, 'Already a member')
  h.state.project.value = projectData({ can_manage: false, can_write: false })
  assert.equal(h.state.openMemberDialog(), false)
  assert.equal(await h.state.submitMember(), false)
  assert.equal(h.state.openEnvironmentDialog(), false)
})

test('project writer can add default environment while member management stays hidden', async t => {
  const calls = []
  const h = await projectHarness(account(), { post: async (url, data) => { calls.push([url, data]); return { data: { id: 9, ...data } } } })
  t.after(h.dispose)
  h.state.project.value = projectData({ can_manage: false, can_write: true, environments: [{ id: 8, is_default: true }] })
  assert.equal(h.state.canManage.value, false)
  assert.equal(h.state.openEnvironmentDialog(), true)
  Object.assign(h.state.environmentForm, { name: ' New ', base_url: 'https://example.test', is_default: true })
  assert.equal(await h.state.submitEnvironment(), true)
  assert.equal(calls[0][0], '/projects/11/environments/')
  assert.equal(calls[0][1].name, 'New')
  assert.equal(h.state.project.value.environments[0].is_default, false)
  assert.equal(h.state.project.value.environments[1].is_default, true)
})

test('project member validation cannot submit after an account switch', async t => {
  const store = account()
  const gate = deferred()
  const calls = []
  const h = await projectHarness(store, { post: async (...args) => calls.push(args) })
  t.after(h.dispose)
  h.state.memberFormRef.value = { validate: () => gate.promise }
  h.state.memberForm.username = 'teammate'
  const saving = h.state.submitMember()
  store.user = { id: 2, email: 'second@example.test' }
  await nextTick()
  gate.resolve(true)
  assert.equal(await saving, false)
  assert.equal(calls.length, 0)
  assert.equal(h.state.savingMember.value, false)
})

test('project list denies viewer action handlers as well as hiding their buttons', async t => {
  const store = account()
  const removed = []
  const h = await loadSfcSetup('src/views/projects/ProjectList.vue', { ...shared(store), '@/utils/api': { default: { get: async () => ({ data: { results: [], count: 0 } }), delete: async url => removed.push(url) } }, 'vue-router': { useRouter: () => ({ push() {} }) } })
  t.after(h.dispose)
  const row = { id: 2, owner: { id: 3 }, can_manage: false }
  assert.equal(h.state.canManageProject(row), false)
  assert.equal(h.state.editProject(row), false)
  assert.equal(await h.state.deleteProject(row), false)
  assert.equal(removed.length, 0)
  assert.equal(h.state.canManageProject({ owner: { id: 1 } }), true)
})
