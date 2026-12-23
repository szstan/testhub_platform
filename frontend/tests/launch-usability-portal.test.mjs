import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'
import test from 'node:test'
import { build } from 'esbuild'
import { compileScript, parse } from '@vue/compiler-sfc'
import { computed, ref } from 'vue'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const filename = resolve(frontend, 'src/views/Home.vue')
const source = await readFile(filename, 'utf8')
const { descriptor } = parse(source, { filename })
const script = compileScript(descriptor, { id: 'home-portal-contract' })

async function loadHome(enabled, isAdmin = false) {
  const opened = []
  const mocks = {
    './WorkInbox.vue': {},
    vue: { computed, ref, onMounted() {}, onUnmounted() {} },
    'vue-router': { useRouter: () => ({ resolve: ({ path }) => ({ href: path }) }), useRoute: () => ({ query: {} }) },
    'vue-i18n': { useI18n: () => ({ t: key => key }) },
    '@/stores/user': { useUserStore: () => ({ isAdmin, user: { id: 1 } }) },
    '@/stores/app': { useAppStore: () => ({ language: 'zh-cn' }) },
    '@/utils/tracker': { track() {} },
    'element-plus': { ElMessage: {}, ElMessageBox: {} },
    '@element-plus/icons-vue': Object.fromEntries(['MagicStick', 'Link', 'Monitor', 'DataLine', 'Cpu', 'Setting', 'ChatDotRound', 'UserFilled', 'ArrowDown', 'Cellphone', 'Tickets', 'Select', 'Odometer', 'Connection', 'Document'].map(key => [key, {}])),
  }
  const bundle = await build({
    stdin: { contents: script.content, resolveDir: frontend },
    bundle: true, write: false, platform: 'node', format: 'cjs',
    define: { 'import.meta.env.VITE_QUALITY_INTELLIGENCE_ENABLED': JSON.stringify(String(enabled)) },
    plugins: [{ name: 'home-contract-imports', setup(builder) {
      builder.onResolve({ filter: /.*/ }, args => {
        assert.ok(args.path in mocks, args.path)
        return { path: args.path, namespace: 'home-mock' }
      })
      builder.onLoad({ filter: /.*/, namespace: 'home-mock' }, args => ({
        contents: Object.keys(mocks[args.path]).map(name => `export const ${name} = __mocks[${JSON.stringify(args.path)}][${JSON.stringify(name)}];`).join('\n'), loader: 'js',
      }))
    } }],
  })
  const module = { exports: {} }
  runInNewContext(bundle.outputFiles[0].text, {
    module, exports: module.exports, __mocks: mocks,
    window: { open: (...args) => opened.push(args) }, console,
  })
  const state = module.exports.default.setup({}, { expose() {} })
  return { state, opened }
}

test('an enabled quality module has its real route and a disabled one cannot be opened', async () => {
  const enabled = await loadHome(true)
  enabled.state.handleNavigate('quality')
  assert.deepEqual(enabled.opened, [['/quality-intelligence/dashboard', '_blank']])
  assert.equal(enabled.state.qualityIntelligenceEnabled, true)
  const disabled = await loadHome(false)
  disabled.state.handleNavigate('quality')
  assert.deepEqual(disabled.opened, [])
  assert.equal(disabled.state.qualityIntelligenceEnabled, false)
})

test('configuration card opens the role-aware overview for both ordinary and administrator users', async () => {
  for (const isAdmin of [false, true]) {
    const home = await loadHome(true, isAdmin)
    home.state.handleNavigate('config')
    assert.deepEqual(home.opened, [['/configuration/overview', '_blank']])
  }
})
