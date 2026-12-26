import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { runInNewContext } from 'node:vm'
import { build } from 'esbuild'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const bundleDir = await mkdtemp(join(frontend, 'node_modules', '.locale-loading-test-'))
const previousLocalStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
const previousDocument = Object.getOwnPropertyDescriptor(globalThis, 'document')
const securityError = () => new DOMException('Storage access is blocked', 'SecurityError')
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  get() { throw securityError() },
})
after(async () => {
  await rm(bundleDir, { recursive: true, force: true })
  if (previousLocalStorage) Object.defineProperty(globalThis, 'localStorage', previousLocalStorage)
  else delete globalThis.localStorage
  if (previousDocument) Object.defineProperty(globalThis, 'document', previousDocument)
  else delete globalThis.document
})

const entrySource = join(bundleDir, 'entry-source.mjs')
const outputDir = join(bundleDir, 'dist')
await writeFile(entrySource, `
  import i18n, { ensureLocaleMessages } from '${resolve(frontend, 'src/locales/index.js').replaceAll('\\', '/')}'
  import { useAppStore } from '${resolve(frontend, 'src/stores/app.js').replaceAll('\\', '/')}'
  import { getSafeStorage } from '${resolve(frontend, 'src/utils/safe-storage.js').replaceAll('\\', '/')}'
  import { createPinia, setActivePinia } from 'pinia'
  export { i18n, ensureLocaleMessages, useAppStore, getSafeStorage, createPinia, setActivePinia }
`)
await build({
  absWorkingDir: frontend,
  entryPoints: [entrySource],
  bundle: true,
  splitting: true,
  platform: 'node',
  format: 'esm',
  outdir: outputDir,
  entryNames: 'entry',
  chunkNames: 'chunk-[name]-[hash]',
  alias: { '@': resolve(frontend, 'src') },
  define: {
    'import.meta.env.DEV': 'false',
    'import.meta.env.VITE_ANALYTICS_ENABLED': 'false',
  },
})

const imported = await import(pathToFileURL(join(outputDir, 'entry.js')))
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  value: {
    values: new Map([['app-lang', 'zh-cn']]),
    getItem(key) { return this.values.get(key) ?? null },
    setItem(key, value) { this.values.set(key, String(value)) },
    removeItem(key) { this.values.delete(key) },
  },
})
const { i18n, useAppStore, getSafeStorage, createPinia, setActivePinia } = imported

const authBundlePath = join(bundleDir, 'auth.mjs')
await build({
  absWorkingDir: frontend,
  stdin: {
    contents: `export { useUserStore } from './src/stores/user.js'; export { createPinia, setActivePinia } from 'pinia';`,
    resolveDir: frontend,
  },
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  alias: { '@': resolve(frontend, 'src') },
  outfile: authBundlePath,
  plugins: [{
    name: 'auth-ui-stubs',
    setup(builder) {
      builder.onResolve({ filter: /^(element-plus|@\/utils\/tracker)$/ }, ({ path }) => ({ path, namespace: 'auth-stubs' }))
      builder.onLoad({ filter: /.*/, namespace: 'auth-stubs' }, () => ({
        contents: 'export const ElMessage = { error() {} }; export const track = () => {};',
        loader: 'js',
      }))
    },
  }],
})
const authImported = await import(pathToFileURL(authBundlePath))
const { useUserStore: useAuthUserStore, createPinia: createAuthPinia, setActivePinia: setAuthActivePinia } = authImported

const trackerSourcePath = resolve(frontend, 'src/utils/tracker.js')
const trackerSource = await readFile(trackerSourcePath, 'utf8')
const trackerBundle = await build({
  stdin: { contents: trackerSource, resolveDir: dirname(trackerSourcePath), sourcefile: trackerSourcePath, loader: 'js' },
  bundle: true,
  write: false,
  platform: 'node',
  format: 'cjs',
  define: { 'import.meta.env.VITE_ANALYTICS_ENABLED': 'true' },
  plugins: [{
    name: 'tracker-api-mock',
    setup(builder) {
      builder.onResolve({ filter: /^@\/utils\/api$/ }, () => ({ path: 'api', namespace: 'tracker-test' }))
      builder.onLoad({ filter: /.*/, namespace: 'tracker-test' }, () => ({
        contents: 'export default { post: async (_url, payload) => { globalThis.__trackerEvents.push(payload); return { data: {} } } }',
        loader: 'js',
      }))
    },
  }],
})

test('locale messages load on demand and language switches retain their translations', async () => {
  setActivePinia(createPinia())
  const appStore = useAppStore()
  globalThis.document = {
    documentLanguage: null,
    querySelector() {
      return { setAttribute: (_name, value) => { this.documentLanguage = value } }
    },
  }

  assert.equal(appStore.language, 'zh-cn')
  assert.equal(i18n.global.t('common.save'), '保存')
  assert.equal(Object.keys(i18n.global.getLocaleMessage('en')).length, 0)

  const pendingEnglish = appStore.setLanguage('en')
  const latestChinese = appStore.setLanguage('zh-cn')
  assert.equal(await pendingEnglish, false)
  assert.equal(await latestChinese, true)
  assert.equal(i18n.global.locale.value, 'zh-cn')
  assert.equal(globalThis.localStorage.getItem('app-lang'), 'zh-cn')
  assert.equal(globalThis.document.documentLanguage, 'zh-cn')

  assert.equal(await appStore.setLanguage('en'), true)
  assert.equal(appStore.language, 'en')
  assert.equal(i18n.global.locale.value, 'en')
  assert.equal(i18n.global.t('common.save'), 'Save')
  assert.equal(globalThis.localStorage.getItem('app-lang'), 'en')
  assert.equal(globalThis.document.documentLanguage, 'en')

  assert.equal(await appStore.setLanguage('zh-cn'), true)
  assert.equal(i18n.global.t('common.save'), '保存')
})

test('locale startup, language persistence, and legacy cleanup survive blocked localStorage', async () => {
  setAuthActivePinia(createAuthPinia())
  const appStore = useAppStore()
  const userStore = useAuthUserStore()
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  const blockedStorage = {
    getItem() { throw securityError() },
    setItem() { throw securityError() },
    removeItem() { throw securityError() },
  }
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: blockedStorage })

  assert.equal(appStore.language, 'zh-cn')
  await assert.doesNotReject(() => appStore.setLanguage('en'))
  assert.equal(getSafeStorage('localStorage').getItem('app-lang'), 'en')
  assert.doesNotThrow(() => userStore.clearSession())

  Object.defineProperty(globalThis, 'localStorage', previous)
  await appStore.setLanguage('zh-cn')
  assert.equal(previous.value.getItem('app-lang'), 'zh-cn')
})

test('analytics session IDs remain optional when sessionStorage getter or methods throw SecurityError', async () => {
  const loadTracker = (storageDescriptor) => {
    const events = []
    const context = {
      module: { exports: {} },
      exports: {},
      __trackerEvents: events,
      URL,
      window: {
        location: { pathname: '/blocked-storage' },
        crypto: { randomUUID: () => 'fallback-session' },
      },
    }
    Object.defineProperty(context, 'sessionStorage', { configurable: true, ...storageDescriptor })
    runInNewContext(trackerBundle.outputFiles[0].text, context, { filename: trackerSourcePath })
    return { tracker: context.module.exports, events }
  }

  const getterBlocked = loadTracker({ get() { throw securityError() } })
  await assert.doesNotReject(() => getterBlocked.tracker.track('getter_blocked'))
  assert.equal(getterBlocked.events[0].session_id, 'fallback-session')

  const methodsBlocked = loadTracker({ value: {
    getItem() { throw securityError() },
    setItem() { throw securityError() },
  } })
  await assert.doesNotReject(() => methodsBlocked.tracker.track('methods_blocked'))
  await assert.doesNotReject(() => methodsBlocked.tracker.track('methods_blocked_again'))
  assert.equal(methodsBlocked.events.length, 2)
  assert.equal(methodsBlocked.events[0].session_id, methodsBlocked.events[1].session_id)
})
