import assert from 'node:assert/strict'
import test from 'node:test'
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')

const emptyConfigResponse = () => ({ data: { results: [] } })

const notificationHarness = async (isAdmin, api = {}) => loadSfcSetup(
  'src/views/ui-automation/notification/NotificationConfigs.vue',
  {
    '@element-plus/icons-vue': { Setting: {} },
    '@/stores/user': { useUserStore: () => ({ isAdmin }) },
    '@/api/core.js': {
      getUnifiedNotificationConfigs: async () => emptyConfigResponse(),
      createUnifiedNotificationConfig: async () => ({ data: {} }),
      updateUnifiedNotificationConfig: async () => ({ data: {} }),
      ...api,
    },
  },
  { URL },
)

test('version selectors retain all readable projects and use writable scope for edits', async t => {
  const projects = Array.from({ length: 37 }, (_, index) => ({
    id: index + 1, name: `Project ${index + 1}`, can_write: index !== 0,
  }))
  const calls = []
  const h = await loadSfcSetup('src/views/versions/VersionList.vue', {
    '@/utils/api': { default: { get: async (...args) => {
      calls.push(args)
      return { data: projects }
    } } },
    dayjs: { default: { format: () => '' } },
    '@element-plus/icons-vue': { Plus: {}, Search: {}, Delete: {} },
  })
  t.after(h.dispose)

  await h.state.fetchProjects()

  assert.deepEqual(calls[0], ['/projects/all/'])
  assert.equal(h.state.projects.value.length, 37)
  assert.equal(h.state.writableProjects.value.length, 36)
  assert.equal(h.state.writableProjects.value[0].id, 2)
  const source = await readFile(resolve(root, 'src/views/versions/VersionList.vue'), 'utf8')
  assert.equal((source.match(/v-for="project in projects"/g) || []).length, 1)
  assert.equal((source.match(/v-for="project in writableProjects"/g) || []).length, 1)
})

test('notification editor hydrates safe configured metadata and omits blank credentials', async t => {
  const updates = []
  const config = {
    id: 9,
    webhook_bots_display: [{
      type: 'dingtalk', name: 'Build notifications', enabled: true,
      enable_ui_automation: true, enable_api_testing: false,
      webhook_url_configured: true, secret_configured: true,
    }],
  }
  const h = await notificationHarness(true, {
    getUnifiedNotificationConfigs: async ({ config_type }) => ({
      data: { results: config_type === 'webhook_dingtalk' ? [config] : [] },
    }),
    updateUnifiedNotificationConfig: async (...args) => { updates.push(args); return { data: {} } },
  })
  t.after(h.dispose)
  await h.mount()

  const bot = h.state.webhookBots.dingtalk
  assert.equal(bot.name, 'Build notifications')
  assert.equal(bot.webhook_url, '')
  assert.equal(bot.secret, '')
  assert.equal(bot.webhook_url_configured, true)
  assert.equal(bot.secret_configured, true)

  h.state.dingtalkFormRef.value = { validate: async () => true }
  assert.equal(await h.state.saveWebhookBot('dingtalk'), true)
  const metadataOnly = updates[0][1].webhook_bots.dingtalk
  assert.equal(metadataOnly.name, 'Build notifications')
  assert.equal(Object.hasOwn(metadataOnly, 'webhook_url'), false)
  assert.equal(Object.hasOwn(metadataOnly, 'secret'), false)

  bot.clear_webhook_url = true
  bot.clear_secret = true
  assert.equal(await h.state.saveWebhookBot('dingtalk'), true)
  const cleared = updates[1][1].webhook_bots.dingtalk
  assert.equal(cleared.webhook_url, null)
  assert.equal(cleared.secret, null)
})

test('non-admin notification viewer makes no admin-only config requests', async t => {
  let requests = 0
  const h = await notificationHarness(false, {
    getUnifiedNotificationConfigs: async () => { requests += 1; return emptyConfigResponse() },
  })
  t.after(h.dispose)

  await h.mount()

  assert.equal(requests, 0)
  assert.equal(await h.state.saveWebhookBot('dingtalk'), false)
  assert.equal(requests, 0)
  const source = await readFile(resolve(root, 'src/views/ui-automation/notification/NotificationConfigs.vue'), 'utf8')
  assert.match(source, /v-if="!isAdmin"/)
  assert.match(source, /v-else class="content-wrapper"/)
})

test('MCP approval button is gated by the backend capability and explains non-approver state', async () => {
  const source = await readFile(resolve(root, 'src/views/mcp/McpConsole.vue'), 'utf8')
  assert.match(source, /v-if="row\.can_approve"/)
  assert.match(source, /mcp\.awaitingIndependentApproval/)
})
