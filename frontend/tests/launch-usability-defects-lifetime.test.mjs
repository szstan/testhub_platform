import assert from 'node:assert/strict'
import test from 'node:test'
import { reactive, nextTick } from 'vue'
import { loadSfcSetup, deferred } from './helpers/sfc-setup.mjs'

const detail = id => ({
  id, title: `Defect ${id}`, status: 'new', comments: [], attachments: [],
  capabilities: { project_role: 'developer', actor_roles: ['developer'], can_edit: true, can_comment: true, can_upload_attachment: true, status_actions: ['resolve'] },
})
async function view(t, getDefect, addComment = async () => ({})) {
  const route = reactive({ params: { id: '15' } })
  const api = Object.fromEntries(['assignDefect', 'closeDefect', 'rejectDefect', 'reopenDefect', 'resolveDefect', 'startProgressDefect', 'uploadDefectAttachment', 'verifyDefect'].map(key => [key, async () => ({})]))
  const h = await loadSfcSetup('src/views/defects/DefectDetail.vue', {
    'vue-router': { useRoute: () => route, useRouter: () => ({ push() {} }) },
    '@element-plus/icons-vue': { Back: {}, Edit: {}, Upload: {} },
    dayjs: { default: () => ({ format: () => '' }) },
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    '@/api/defects': {
      ...api, getDefect, addDefectComment: addComment,
      getDefectAssignees: async params => ({ data: {
        count: 0, next: null, results: [],
        selected: params.selected_id ? { id: Number(params.selected_id), username: 'scoped-assignee' } : null
      } }),
    },
    './options': { getOptionLabel: () => '', getOptionType: () => 'info', priorityOptions: [], severityOptions: [], statusOptions: [] },
  })
  t.after(h.dispose)
  return { ...h, route }
}

test('a defect response after leaving the view cannot restore a loaded writable record', async t => {
  const late = deferred()
  const h = await view(t, () => late.promise)
  const pending = h.state.loadDefect()
  h.dispose()
  late.resolve({ data: detail(15) })
  await pending
  assert.equal(h.state.loaded.value, false)
  assert.equal(Object.keys(h.state.defect.value).length, 0)
})

test('an old comment completion cannot clear a new defect draft or close its action dialog', async t => {
  const comment = deferred()
  const h = await view(t, async id => ({ data: detail(Number(id)) }), () => comment.promise)
  await h.state.loadDefect()
  h.state.commentContent.value = 'Comment on A'
  const pending = h.state.submitComment()
  h.route.params.id = '16'
  await nextTick()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(h.state.defect.value.id, 16)
  h.state.commentContent.value = 'Unsaved draft on B'
  h.state.openAction('resolve')
  const messageCount = h.messages.length
  comment.resolve({ data: {} })
  await pending
  assert.equal(h.state.commentContent.value, 'Unsaved draft on B')
  assert.equal(h.state.actionDialogVisible.value, true)
  assert.equal(h.messages.length, messageCount)
  assert.equal(h.state.defect.value.id, 16)
})
