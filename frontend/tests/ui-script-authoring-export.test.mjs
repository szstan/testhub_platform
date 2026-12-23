import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { loadSfcSetup } from './helpers/sfc-setup.mjs'
import { downloadScriptFile } from '../src/utils/script-download.mjs'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')

const buildBrowserEnvironment = () => {
  const downloads = []
  const revocations = []
  const environment = {
    Blob: class FakeBlob {
      constructor(parts, options) {
        this.parts = parts
        this.options = options
      }
    },
    URL: {
      createObjectURL(blob) {
        downloads.push({ blob })
        return 'blob:script-export'
      },
      revokeObjectURL(url) { revocations.push(url) },
    },
    document: {
      body: { appendChild(link) { downloads.at(-1).link = link } },
      createElement() {
        return {
          click() { this.clicked = true },
          remove() { this.removed = true },
        }
      },
    },
    setTimeout(callback) { callback() },
  }
  return { environment, downloads, revocations }
}

test('script export downloads source locally with a safe filename and language extension', () => {
  const { environment, downloads, revocations } = buildBrowserEnvironment()
  const filename = downloadScriptFile({ name: '../checkout: flow', language: 'python', content: 'print("ok")' }, environment)

  assert.equal(filename, '_checkout_ flow.py')
  assert.equal(downloads[0].link.download, filename)
  assert.equal(downloads[0].link.href, 'blob:script-export')
  assert.equal(downloads[0].link.clicked, true)
  assert.equal(downloads[0].link.removed, true)
  assert.deepEqual(downloads[0].blob.parts, ['print("ok")'])
  assert.equal(downloads[0].blob.options.type, 'text/plain;charset=utf-8')
  assert.deepEqual(revocations, ['blob:script-export'])
})

test('script editor and saved script list expose authoring-only local export', async t => {
  const exports = []
  let createCalls = 0
  const api = {
    getUiProjects: async () => ({ data: [] }),
    createTestScript: async () => { createCalls += 1; return { data: {} } },
    getElementTree: async () => ({ data: [] }),
    getElementGroupTree: async () => ({ data: [] }),
    validateElementLocator: async () => ({ data: { is_valid: true } }),
    getTestScripts: async () => ({ data: { results: [], count: 0 } }),
    updateTestScript: async () => ({ data: {} }),
    deleteTestScript: async () => ({ data: {} }),
  }
  const icons = { Search: {}, Plus: {}, View: {}, Document: {}, Check: {}, Delete: {}, Operation: {}, Folder: {}, Download: {}, Edit: {}, EditPen: {} }
  const download = { downloadScriptFile: script => exports.push({ ...script }) }
  const editor = await loadSfcSetup('src/views/ui-automation/scripts/ScriptEditorEnhanced.vue', {
    '@element-plus/icons-vue': icons,
    '@/api/ui_automation': api,
    '@/utils/script-download.mjs': download,
  })
  t.after(editor.dispose)
  editor.state.scriptContent.value = 'print("draft")'
  editor.state.scriptLanguage.value = 'python'
  editor.state.exportScript()

  const list = await loadSfcSetup('src/views/ui-automation/scripts/ScriptList.vue', {
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
    '@/api/ui_automation': api,
    '@/utils/script-download.mjs': download,
  })
  t.after(list.dispose)
  const saved = { id: 21, project: 7, name: 'Saved check', language: 'javascript', content: 'console.log("saved")' }
  list.state.selectedProject.value = 7
  list.state.scripts.value = [saved]
  list.state.exportScript({ ...saved, project: 8 })
  list.state.exportScript({ ...saved, id: 22 })
  assert.equal(exports.length, 1, 'foreign and stale rows must not be exported')
  list.state.exportScript(list.state.scripts.value[0])

  assert.deepEqual(exports, [
    { name: 'ui-automation-script', language: 'python', content: 'print("draft")' },
    saved,
  ])
  assert.equal(createCalls, 0)

  const editorTemplate = await readFile(resolve(frontend, 'src/views/ui-automation/scripts/ScriptEditorEnhanced.vue'), 'utf8')
  const listTemplate = await readFile(resolve(frontend, 'src/views/ui-automation/scripts/ScriptList.vue'), 'utf8')
  const suiteTemplate = await readFile(resolve(frontend, 'src/views/ui-automation/suites/SuiteList.vue'), 'utf8')
  assert.match(editorTemplate, /scriptEditor\.authoringOnly/)
  assert.match(editorTemplate, /@click="exportScript"/)
  assert.match(listTemplate, /script\.capabilityNotice/)
  assert.match(listTemplate, /@click="exportScript\(row\)"/)
  assert.match(suiteTemplate, /suite\.scriptCapability/)
})
