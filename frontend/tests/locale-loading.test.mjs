import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { build } from 'esbuild'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const bundleDir = await mkdtemp(join(frontend, 'node_modules', '.locale-loading-test-'))
after(async () => {
  await rm(bundleDir, { recursive: true, force: true })
  delete globalThis.localStorage
  delete globalThis.document
})

const entrySource = join(bundleDir, 'entry-source.mjs')
const outputDir = join(bundleDir, 'dist')
await writeFile(entrySource, `
  import i18n, { ensureLocaleMessages } from '${resolve(frontend, 'src/locales/index.js').replaceAll('\\', '/')}'
  import { useAppStore } from '${resolve(frontend, 'src/stores/app.js').replaceAll('\\', '/')}'
  import { createPinia, setActivePinia } from 'pinia'
  export { i18n, ensureLocaleMessages, useAppStore, createPinia, setActivePinia }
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
  define: { 'import.meta.env.DEV': 'false' },
})

globalThis.localStorage = {
  values: new Map([['app-lang', 'zh-cn']]),
  getItem(key) { return this.values.get(key) ?? null },
  setItem(key, value) { this.values.set(key, String(value)) },
  removeItem(key) { this.values.delete(key) },
}
const { i18n, useAppStore, createPinia, setActivePinia } = await import(pathToFileURL(join(outputDir, 'entry.js')))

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
