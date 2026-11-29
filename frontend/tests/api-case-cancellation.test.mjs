import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { afterEach, test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'
import { build } from 'esbuild'
import { nextTick } from 'vue'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const instances = []
afterEach(() => instances.splice(0).forEach(instance => instance.dispose()))

async function loadApiService(request) {
  const source = await readFile(resolve(frontend, 'src/api/api-test-cases.js'), 'utf8')
  const result = await build({
    stdin: { contents: source, resolveDir: resolve(frontend, 'src/api'), sourcefile: 'api-test-cases.js' },
    bundle: true,
    write: false,
    platform: 'node',
    format: 'cjs',
    plugins: [{
      name: 'api-request-mock',
      setup(builder) {
        builder.onResolve({ filter: /^@\/utils\/api$/ }, () => ({ path: 'api-request-mock', namespace: 'api-test' }))
        builder.onLoad({ filter: /.*/, namespace: 'api-test' }, () => ({ contents: 'export default __apiRequest', loader: 'js' }))
      }
    }]
  })
  const module = { exports: {} }
  runInNewContext(result.outputFiles[0].text, { module, exports: module.exports, __apiRequest: request })
  return module.exports
}

test('real RunPanel cancellation calls the API and stops active polling at CANCELLED', async () => {
  const calls = []
  const service = await loadApiService(config => {
    calls.push(config)
    if (config.url.endsWith('/cancel/')) {
      return Promise.resolve({ data: { id: 901, status: 'CANCELLED', cancel_requested: true } })
    }
    return Promise.resolve({ data: { id: 901, status: 'RUNNING' } })
  })
  const instance = await loadSfcSetup(
    'src/views/api-testing/components/ApiCaseRunPanel.vue',
    { '@/api/api-test-cases': service },
    {},
    { visible: true, execution: { id: 901, status: 'RUNNING' } }
  )
  instances.push(instance)
  await nextTick()
  const stalePoll = instance.timers[0]

  await instance.state.cancelExecution()

  assert.deepEqual(plain(calls), [{ url: '/api-testing/case-executions/901/cancel/', method: 'post' }])
  assert.equal(instance.state.currentExecution.value.status, 'CANCELLED')
  assert.equal(instance.state.statusLabel('CANCELLED'), '已取消')
  assert.equal(instance.state.canceling.value, false)
  assert.ok(instance.events.some(([name, value]) => name === 'terminal' && value.status === 'CANCELLED'))

  stalePoll?.()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls.length, 1)

  const source = await readFile(resolve(frontend, 'src/views/api-testing/components/ApiCaseRunPanel.vue'), 'utf8')
  assert.match(source, /@click="cancelExecution"/)
  assert.match(source, /Requests accepted before cancellation may start or finish; later requests are not accepted\./)
})

test('real History SFC recognizes and labels the persisted CANCELLED state', async () => {
  const calls = []
  const service = await loadApiService(config => {
    calls.push(config)
    return Promise.resolve({ data: {
      count: 1,
      results: [{ id: 902, status: 'CANCELLED', cancel_requested: true, test_case_name: 'cancelled' }]
    } })
  })
  const instance = await loadSfcSetup(
    'src/views/api-testing/components/ApiCaseExecutionHistory.vue',
    { '@/api/api-test-cases': service },
    {},
    { visible: true, testCaseId: 77, pageSize: 10 }
  )
  instances.push(instance)

  await instance.state.loadHistory()

  assert.equal(instance.state.rows.value[0].status, 'CANCELLED')
  assert.equal(instance.state.statusLabel('CANCELLED'), '已取消')
  assert.deepEqual(plain(calls.at(-1)), {
    url: '/api-testing/test-cases/77/executions/',
    method: 'get',
    params: { page: 1, page_size: 10 }
  })
})
