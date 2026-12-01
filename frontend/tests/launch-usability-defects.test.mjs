import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { baseParse } from '@vue/compiler-dom'
import { parse as parseSfc } from '@vue/compiler-sfc'
import { reactive } from 'vue'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

const record = {
  id: 15,
  code: 'BUG-20261129-0015',
  title: 'Login failure',
  status: 'new',
  project: { id: 2, name: 'Project' },
  reporter: { id: 9, username: 'reporter' },
  assignee: null,
  capabilities: {
    project_role: 'developer',
    actor_roles: ['developer'],
    can_edit: true,
    can_delete: false,
    can_comment: true,
    can_upload_attachment: true,
    status_actions: ['resolve']
  }
}

async function setup({ getDefect = async () => ({ data: record }) } = {}) {
  const route = reactive({ params: { id: String(record.id) } })
  const calls = []
  const h = await loadSfcSetup('src/views/defects/DefectDetail.vue', {
    'vue-router': {
      useRoute: () => route,
      useRouter: () => ({ push(path) { calls.push(['navigate', path]) } })
    },
    '@element-plus/icons-vue': { Back: {}, Edit: {}, Upload: {} },
    dayjs: { default: value => ({ format: () => value || '-' }) },
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    '@/api/defects': {
      getDefect,
      getDefectAssignees: async params => ({ data: {
        count: 0, next: null, results: [],
        selected: params.selected_id ? { id: Number(params.selected_id), username: 'scoped-assignee' } : null
      } }),
      async addDefectComment(...args) { calls.push(['comment', ...args]) },
      async assignDefect(...args) { calls.push(['assign', ...args]) },
      async closeDefect(...args) { calls.push(['close', ...args]) },
      async rejectDefect(...args) { calls.push(['reject', ...args]) },
      async reopenDefect(...args) { calls.push(['reopen', ...args]) },
      async resolveDefect(...args) { calls.push(['resolve', ...args]) },
      async startProgressDefect(...args) { calls.push(['start-progress', ...args]) },
      async uploadDefectAttachment(...args) { calls.push(['upload', ...args]) },
      async verifyDefect(...args) { calls.push(['verify', ...args]) }
    },
    './options': {
      getOptionLabel: (_options, value) => value || '-',
      getOptionType: () => 'info',
      priorityOptions: [],
      severityOptions: [],
      statusOptions: []
    }
  })
  await h.mount()
  return { ...h, calls, route }
}

test('failed detail loading is an explicit retry state and blocks every write until success', async t => {
  let fail = true
  const h = await setup({
    getDefect: async () => {
      if (fail) throw new Error('detail unavailable')
      return { data: record }
    }
  })
  t.after(h.dispose)

  assert.equal(h.state.loaded.value, false)
  assert.match(h.state.loadError.value, /defects\.detail\.loadError/)
  h.state.openAction('assign')
  await h.state.submitAction()
  h.state.commentContent.value = 'blocked comment'
  await h.state.submitComment()
  await h.state.uploadAttachment({ name: 'evidence.txt', raw: { name: 'evidence.txt', size: 1 } })
  assert.equal(h.state.actionDialogVisible.value, false)
  assert.deepEqual(h.calls, [])

  fail = false
  await h.state.loadDefect()
  assert.equal(h.state.loaded.value, true)
  assert.equal(h.state.loadError.value, '')
})

test('the detail exposes only the backend-authorized state actions and write capabilities', async t => {
  const h = await setup()
  t.after(h.dispose)

  assert.deepEqual(h.state.availableActions.value.map(action => action.key), ['resolve'])
  h.state.openAction('assign')
  assert.equal(h.state.actionDialogVisible.value, false)
  h.state.openAction('resolve')
  assert.equal(h.state.actionDialogVisible.value, true)

  h.state.defect.value.capabilities = { ...record.capabilities, can_comment: false, can_upload_attachment: false }
  h.state.commentContent.value = 'blocked comment'
  await h.state.submitComment()
  await h.state.uploadAttachment({ name: 'evidence.txt', raw: { name: 'evidence.txt', size: 1 } })
  assert.deepEqual(h.calls, [])
})

test('the template keeps error/retry and all record actions behind successful detail loading', async () => {
  const source = await readFile(new URL('../src/views/defects/DefectDetail.vue', import.meta.url), 'utf8')
  const { descriptor, errors } = parseSfc(source)
  assert.deepEqual(errors, [])
  const ast = baseParse(descriptor.template.content)
  const nodes = []
  const visit = node => {
    if (node.type === 1) nodes.push(node)
    node.children?.forEach(visit)
  }
  visit(ast)

  assert.ok(nodes.some(node => node.tag === 'el-alert' && node.props.some(
    prop => prop.type === 7 && prop.name === 'else-if' && prop.exp?.content === 'loadError'
  )))
  assert.ok(nodes.some(node => node.tag === 'el-button' && node.children.some(
    child => child.type === 5 && child.content?.content === "$t('defects.detail.retry')"
  ) && node.props.some(prop => prop.type === 7 && prop.name === 'on' && prop.exp?.content === 'loadDefect')))
  assert.ok(nodes.some(node => node.props.some(
    prop => prop.type === 7 && prop.name === 'for' && prop.exp?.content.includes('availableActions')
  )))
  assert.ok(nodes.some(node => node.tag === 'el-button' && node.children.some(
    child => child.type === 2 && child.content.trim() === '编辑'
  ) && node.props.some(prop => prop.type === 7 && prop.name === 'if' && prop.exp?.content.includes('canEdit'))))
  assert.ok(nodes.some(node => node.tag === 'el-button' && node.children.some(
    child => child.type === 2 && child.content.trim() === '发表评论'
  ) && node.props.some(prop => prop.type === 7 && prop.name === 'if' && prop.exp?.content.includes('canComment'))))
  assert.ok(nodes.some(node => node.tag === 'el-upload' && node.props.some(
    prop => prop.type === 7 && prop.name === 'if' && prop.exp?.content.includes('canUploadAttachment')
  )))
  assert.ok(nodes.some(node => node.tag === 'template' && node.props.some(
    prop => prop.type === 7 && prop.name === 'else-if' && prop.exp?.content === 'loaded'
  )))
})
