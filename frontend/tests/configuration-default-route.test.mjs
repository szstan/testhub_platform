import assert from 'node:assert/strict'
import test from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'
import { build } from 'esbuild'
import { createRouter, createMemoryHistory } from 'vue-router'
import { uiWorkbenchReturnLocation } from '../src/utils/ui-project-context.mjs'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')

async function configuredRouter(isAdmin, overrides = {}) {
  const store = { isAdmin, isAuthenticated: true, accessToken: 'fixture', initAuth: async () => {}, ...overrides }
  const mocks = {
    'vue-router': {
      createRouter: options => createRouter({ ...options, history: createMemoryHistory() }),
      createWebHistory: () => null,
    },
    '@/stores/user': { useUserStore: () => store },
    '@/utils/tracker': { trackPageView() {} },
    '@/utils/api': { default: { post: async () => { throw new Error('Unexpected API request') } } },
    '@/utils/ui-project-context.mjs': { uiWorkbenchReturnLocation },
  }
  const bundle = await build({
    entryPoints: [resolve(frontend, 'src/router/index.js')],
    bundle: true, write: false, platform: 'node', format: 'cjs',
    define: { 'import.meta.env.VITE_QUALITY_INTELLIGENCE_ENABLED': '"true"' },
    plugins: [{
      name: 'route-navigation-fixtures',
      setup(builder) {
        builder.onResolve({ filter: /.*/ }, args => {
          if (args.kind === 'entry-point') return null
          if (args.path in mocks) return { path: args.path, namespace: 'route-mock' }
          if (args.path.endsWith('.vue')) return { path: args.path, namespace: 'route-component' }
          throw new Error(`Unexpected router dependency: ${args.path}`)
        })
        builder.onLoad({ filter: /.*/, namespace: 'route-mock' }, args => ({
          contents: Object.keys(mocks[args.path]).map(name => name === 'default'
            ? `export default __routeMocks[${JSON.stringify(args.path)}].default;`
            : `export const ${name} = __routeMocks[${JSON.stringify(args.path)}][${JSON.stringify(name)}];`).join('\n'),
          loader: 'js',
        }))
        builder.onLoad({ filter: /.*/, namespace: 'route-component' }, () => ({
          contents: 'export default { render() { return null } };', loader: 'js',
        }))
      },
    }],
  })
  const module = { exports: {} }
  runInNewContext(bundle.outputFiles[0].text, { module, exports: module.exports, __routeMocks: mocks, console })
  return module.exports.default
}

test('SSO route uses the cookie-locking store action and removes the redeemed code', async () => {
  const redeemed = []
  const router = await configuredRouter(false, {
    accessToken: '',
    redeemExchangeCode: async code => { redeemed.push(code) },
  })
  await router.push('/docs-center?code=synthetic-code&from=module')
  assert.deepEqual(redeemed, ['synthetic-code'])
  assert.equal(router.currentRoute.value.query.code, undefined)
  assert.equal(router.currentRoute.value.query.from, 'module')
})

test('configuration root reaches an accessible page for ordinary and administrator actors', async () => {
  for (const isAdmin of [false, true]) {
    const router = await configuredRouter(isAdmin)
    await router.push('/configuration')
    assert.equal(router.currentRoute.value.path, '/configuration/overview')
    assert.equal(router.currentRoute.value.name, 'ConfigOverview')
    assert.equal(router.currentRoute.value.meta.requiresAdmin, undefined)
  }
})

test('module roots resolve to their own named child with and without a trailing slash', async () => {
  const targets = {
    '/ai-generation': '/ai-generation/requirement-analysis',
    '/api-testing': '/api-testing/dashboard',
    '/ui-automation': '/ui-automation/dashboard',
    '/ai-intelligent-mode': '/ai-intelligent-mode/testing',
    '/defects': '/defects/dashboard',
    '/llm-judge': '/llm-judge/dashboard',
    '/app-automation': '/app-automation/dashboard',
    '/monitor': '/monitor/dashboard',
    '/performance-testing': '/performance-testing/dashboard',
    '/quality-intelligence': '/quality-intelligence/dashboard',
    '/mcp': '/mcp/console',
  }
  const router = await configuredRouter(false)
  for (const [entry, expected] of Object.entries(targets)) {
    for (const suffix of ['', '/']) {
      await router.push(`${entry}${suffix}?from=module-entry`)
      assert.equal(router.currentRoute.value.path, expected, entry + suffix)
      assert.ok(router.currentRoute.value.name, entry + suffix)
      assert.equal(router.currentRoute.value.query.from, 'module-entry')
    }
  }
})

test('the explicit AI model configuration route retains administrator enforcement', async () => {
  const ordinary = await configuredRouter(false)
  await ordinary.push('/configuration/ai-model')
  assert.equal(ordinary.currentRoute.value.name, 'ConfigOverview')
  const admin = await configuredRouter(true)
  await admin.push('/configuration/ai-model')
  assert.equal(admin.currentRoute.value.name, 'ConfigAIModel')
})

test('administrator-only configuration children never load for ordinary users', async () => {
  const ordinary = await configuredRouter(false)
  const admin = await configuredRouter(true)
  for (const [path, name] of [
    ['/configuration/prompt-config', 'ConfigPromptConfig'],
    ['/configuration/ai-mode', 'ConfigAIMode'],
    ['/configuration/scheduled-task', 'ConfigScheduledTask'],
    ['/configuration/dify', 'DifyConfig'],
  ]) {
    await ordinary.push(path)
    assert.equal(ordinary.currentRoute.value.name, 'ConfigOverview', path)
    assert.equal(ordinary.currentRoute.value.query.forbidden, 'admin')
    await admin.push(path)
    assert.equal(admin.currentRoute.value.name, name, path)
  }
  // Browser environment checks remain available to authenticated project users.
  await ordinary.push('/configuration/ui-env')
  assert.equal(ordinary.currentRoute.value.name, 'ConfigUIEnv')
})
