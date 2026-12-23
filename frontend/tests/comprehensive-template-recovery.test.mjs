import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { runInNewContext } from 'node:vm'
import { compile } from '@vue/compiler-dom'
import { parse } from '@vue/compiler-sfc'
import { renderToString } from '@vue/server-renderer'
import * as Vue from 'vue'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'
import * as deviceExecution from '../src/utils/app-automation-device-execution.mjs'

const vnodeText = nodes => (Array.isArray(nodes) ? nodes : [nodes]).map(node => {
  if (typeof node === 'string') return node
  if (Array.isArray(node?.children)) return vnodeText(node.children)
  return typeof node?.children === 'string' ? node.children : ''
}).join('')

// Render the real template as well as its setup script. The existing setup-only
// tests cannot detect a removed binding still referenced by a control.
async function renderTemplate(relativePath, state) {
  const file = new URL(`../${relativePath}`, import.meta.url)
  const { descriptor } = parse(await readFile(file, 'utf8'))
  const template = descriptor.template.content
  const compiled = compile(template, { mode: 'function', prefixIdentifiers: true }).code
  const render = runInNewContext(`(function () { ${compiled} })()`, { Vue })
  const warnings = []
  const buttons = []
  const app = Vue.createSSRApp({ setup: () => ({ ...state }), render })
  app.config.globalProperties.$t = key => key
  app.config.warnHandler = message => warnings.push(message)
  for (const tag of new Set([...template.matchAll(/<(el-[\w-]+)\b/g)].map(match => match[1]))) {
    if (tag === 'el-table-column') {
      app.component(tag, { inheritAttrs: false, setup: (_props, { slots }) => () => slots.default?.({ row: { id: 1, name: 'Owned fixture', status: 'draft', project: 1 } }) || [] })
    } else if (tag === 'el-icon') {
      app.component(tag, { setup: () => () => Vue.h('span') })
    } else if (tag === 'el-alert') {
      app.component(tag, { props: ['title'], setup: (props, { slots }) => () => Vue.h('section', { role: 'alert' }, [props.title, slots.default?.()]) })
    } else if (tag === 'el-button') {
      app.component(tag, {
        props: ['disabled'],
        setup: (props, { slots, attrs }) => () => {
          const children = slots.default?.()
          buttons.push({ text: vnodeText(children), disabled: props.disabled, click: attrs.onClick })
          return Vue.h('button', { disabled: props.disabled }, children)
        }
      })
    } else {
      app.component(tag, { setup: (_props, { slots }) => () => Vue.h('div', {}, slots.default?.() || []) })
    }
  }
  app.component('Search', { render: () => Vue.h('span') })
  app.directive('loading', { getSSRProps: () => ({}) })
  return { html: await renderToString(app), warnings, buttons }
}

async function appView(t) {
  const h = await loadSfcSetup('src/views/app-automation/test-cases/TestCaseList.vue', {
    '@element-plus/icons-vue': { Refresh: {}, Search: {} },
    '@/utils/app-automation-helpers': { getExecutionStatusType: value => value, getExecutionStatusText: value => value, getDisplayStatus: () => ({ type: 'info', text: 'owned' }), formatDateTime: value => value },
    '@/utils/app-automation-device-execution.mjs': deviceExecution,
    '@/utils/app-automation-report.mjs': { openAppExecutionReport() {} },
    '@/utils/websocket': { buildWebSocketUrl: () => '', issueWebSocketTicket: async () => '' },
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 }, getSessionGeneration: () => 1 }) },
    '@/api/app-automation': Object.fromEntries([
      'getAppProjects', 'getPackageList', 'getTestCaseList', 'deleteTestCase', 'executeTestCase', 'getExecutionList', 'getExecutionDetail', 'stopExecution', 'getWsStatus', 'getAppDevice', 'batchExecuteTestCases'
    ].map(name => [name, async () => ({ data: [] })]))
  })
  t.after(h.dispose)
  return h
}

test('APP rendered execution controls use defined state and preserve optional context behavior', async t => {
  const h = await appView(t)
  h.state.availableDevices.value = [{ id: 1, status: 'online' }]
  h.state.form.value.deviceId = 1
  h.state.selectedCases.value = [{ id: 1 }]
  h.state.projectsLoadError.value = true
  const rendered = await renderTemplate('src/views/app-automation/test-cases/TestCaseList.vue', h.state)
  assert.deepEqual(rendered.warnings.filter(message => /was accessed during render but is not defined/.test(message)), [])
  assert.match(rendered.html, /appAutomation\.testCase\.contextOptionsFailed/)
  // Failed optional catalog loading does not block a device-ready run with no
  // explicitly selected project/package; device readiness itself still gates it.
  const runText = 'appAutomation.common.run'
  const runButton = rendered.buttons.find(button => button.text.includes(runText))
  assert.ok(runButton)
  assert.equal(Boolean(runButton.disabled), false)
  h.state.devicesLoadError.value = true
  const failedDevice = await renderTemplate('src/views/app-automation/test-cases/TestCaseList.vue', h.state)
  assert.ok(failedDevice.buttons.filter(button => button.text.includes(runText)).every(button => button.disabled))
})

async function clustersView(t, readHistory, readProjects = async () => ({ data: [] })) {
  const h = await loadSfcSetup('src/views/quality-intelligence/FailureClusters.vue', {
    '@element-plus/icons-vue': { Refresh: {} },
    '@/utils/api': { default: { get: readProjects } },
    '@/api/quality-intelligence': {
      getQualityFailureClusters: readHistory,
      getQualityFailureClusterHistory: async () => { throw new Error('Unexpected detail request') },
      assignQualityFailureCluster: async () => {}, createQualityFailureDefect: async () => {}, linkQualityFailureDefect: async () => {}, mapQualityFailureClusterProject: async () => {}
    }
  })
  t.after(h.dispose)
  return h
}

test('cluster history errors render inline, do not claim empty data, and retry actual history independently', async t => {
  let fail = true
  let reads = 0
  const h = await clustersView(t, async () => {
    reads += 1
    if (fail) throw Object.assign(new Error('History unavailable'), { response: { data: { detail: 'History unavailable' } } })
    return { data: { count: 1, results: [{ id: 1, signature: 'Restored history' }] } }
  })
  await h.state.load()
  const failed = await renderTemplate('src/views/quality-intelligence/FailureClusters.vue', h.state)
  assert.match(failed.html, /History unavailable/)
  assert.doesNotMatch(failed.html, /qualityIntelligence\.clusters\.empty/)
  assert.equal(h.state.projectOptionsError.value, '')
  const retry = failed.buttons.find(button => button.text.includes('testcase.retry'))
  assert.equal(typeof retry?.click, 'function')
  fail = false
  await retry.click()
  assert.equal(reads, 2)
  assert.equal(h.state.error.value, '')
  assert.equal(h.state.clusters.value[0].signature, 'Restored history')
  const restored = await renderTemplate('src/views/quality-intelligence/FailureClusters.vue', h.state)
  assert.doesNotMatch(restored.html, /History unavailable/)
})

test('genuine empty clusters remain distinct from a failed optional project directory', async t => {
  const h = await clustersView(t, async () => ({ data: { count: 0, results: [] } }), async () => { throw new Error('Projects unavailable') })
  await h.state.load()
  const rendered = await renderTemplate('src/views/quality-intelligence/FailureClusters.vue', h.state)
  assert.equal(h.state.error.value, '')
  assert.match(rendered.html, /qualityIntelligence\.clusters\.empty/)
  assert.match(rendered.html, /qualityIntelligence\.clusters\.optionsFailed/)
})
