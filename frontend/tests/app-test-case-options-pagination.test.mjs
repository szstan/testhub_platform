import assert from 'node:assert/strict'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'
import { build } from 'esbuild'
import { test } from 'node:test'
import { readFile } from 'node:fs/promises'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const plain = value => JSON.parse(JSON.stringify(value))
const cases = Array.from({ length: 101 }, (_, index) => ({ id: index + 1, name: `Case ${index + 1}` }))

async function loadCaseOptions(getTestCaseList) {
  const filename = resolve(frontend, 'src/api/app-test-case-options.js')
  const source = await readFile(filename, 'utf8')
  const bundle = await build({
    stdin: { contents: source, resolveDir: dirname(filename), sourcefile: filename, loader: 'js' },
    bundle: true, write: false, platform: 'node', format: 'cjs',
    plugins: [{
      name: 'test-case-options-api',
      setup(builder) {
        builder.onResolve({ filter: /^\.\/app-automation$/ }, () => ({ path: 'api', namespace: 'case-options-test' }))
        builder.onLoad({ filter: /.*/, namespace: 'case-options-test' }, () => ({
          contents: 'export const getTestCaseList = __getTestCaseList;', loader: 'js',
        }))
      },
    }],
  })
  const module = { exports: {} }
  runInNewContext(bundle.outputFiles[0].text, {
    module, exports: module.exports, __getTestCaseList: getTestCaseList,
  }, { filename })
  return module.exports
}


test('suite case choices follow bounded pages while retaining selected project scope', async () => {
  const calls = []
  const api = await loadCaseOptions(async params => {
    calls.push(plain(params))
    return { data: {
      count: cases.length,
      next: params.page === 1 ? 'https://untrusted.invalid/not-followed?page=2' : null,
      results: params.page === 1 ? cases.slice(0, 100) : cases.slice(100),
    } }
  })

  const result = await api.getAllAppTestCases({ project: 8, page: 99, page_size: 500 })
  assert.equal(result.length, 101)
  assert.equal(result[100].id, 101)
  assert.deepEqual(calls, [
    { project: 8, page: 1, page_size: 100 },
    { project: 8, page: 2, page_size: 100 },
  ])
})


test('suite case pagination rejects changed, incomplete, duplicate, and malformed pages', async () => {
  for (const scenario of ['changed-count', 'incomplete', 'duplicate', 'missing-next', 'oversized-count']) {
    const api = await loadCaseOptions(async params => {
      if (scenario === 'oversized-count') {
        return { data: { count: 10001, next: null, results: [] } }
      }
      if (scenario === 'missing-next') return { data: { count: 1, results: [cases[0]] } }
      if (params.page === 1) {
        return { data: { count: 101, next: '/page=2', results: cases.slice(0, 100) } }
      }
      if (scenario === 'changed-count') return { data: { count: 102, next: null, results: cases.slice(100) } }
      if (scenario === 'duplicate') return { data: { count: 101, next: null, results: [cases[0]] } }
      return { data: { count: 101, next: null, results: [] } }
    })
    await assert.rejects(api.getAllAppTestCases(), undefined, scenario)
  }
})

test('legacy unpaginated test case arrays remain supported', async () => {
  const api = await loadCaseOptions(async () => ({ data: { success: true, data: cases } }))
  assert.equal((await api.getAllAppTestCases()).length, 101)
})
