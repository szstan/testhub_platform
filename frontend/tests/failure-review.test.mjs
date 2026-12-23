import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { loadSfcSetup, deferred, plain } from './helpers/sfc-setup.mjs'

const cluster = {
  signature: 'sig-1',
  category: 'PRODUCT',
  subtype: 'assertion',
  count: 2,
  case_count: 2,
  cases: ['case.one', 'case.two'],
  evidence_digest: 'digest-1',
  human_review: { reviewed_case_count: 0, case_count: 2, complete: false, category: '' },
  ai_suggestion: { id: 7, status: 'proposed', category: 'PRODUCT', confidence: 0.8, rationale: 'Expected and actual values differ.' },
}
const analysis = (jobId, suggestion = cluster.ai_suggestion) => ({
  job_id: jobId,
  cluster_count: 1,
  failure_case_count: 2,
  reviewed_case_count: 0,
  review_coverage: 0,
  fully_reviewed_cluster_count: 0,
  cluster_review_coverage: 0,
  ai_suggestion_count: suggestion ? 1 : 0,
  ai_coverage: suggestion ? 1 : 0,
  ai_reviewed_cluster_count: 0,
  ai_agreement_count: 0,
  ai_agreement_rate: null,
  ai_available: true,
  ai_unavailable_reason: '',
  clusters: [{ ...cluster, ai_suggestion: suggestion }],
})

async function failureReviewHarness(t, { canWrite = true, getAnalysis, getCases, createSuggestion, saveReview, getJob } = {}) {
  const calls = { suggestion: [], review: [], job: [], caseKeys: [] }
  const route = { query: {} }
  const harness = await loadSfcSetup('src/views/executions/FailureReview.vue', {
    'vue-router': { useRoute: () => route },
    '@/utils/api': {
      default: {
        get: async url => {
          calls.job.push(url)
          return getJob ? getJob(url) : { data: { id: Number(url.match(/jobs\/(\d+)/)?.[1]), can_write: canWrite } }
        },
      },
    },
    '@/api/executions.js': {
      getExecutionFailureAnalysis: async id => getAnalysis ? getAnalysis(id) : { data: analysis(id) },
      getExecutionFailureCases: async (...args) => {
        calls.caseKeys.push(args)
        return getCases ? getCases(...args) : { data: { count: 0, results: [] } }
      },
      createExecutionFailureSuggestion: async (...args) => {
        calls.suggestion.push(args)
        return createSuggestion ? createSuggestion(...args) : { data: { id: 9 } }
      },
      saveExecutionFailureReview: async (...args) => {
        calls.review.push(args)
        return saveReview ? saveReview(...args) : { data: { saved_case_count: 2 } }
      },
    },
  })
  t.after(harness.dispose)
  return { ...harness, calls, route }
}

test('FailureReview requests server-owned AI advice and submits only human category feedback by signature', async t => {
  const h = await failureReviewHarness(t)
  const state = h.state
  state.jobId.value = 41
  await state.load()

  assert.equal(state.currentJobCanWrite.value, true)
  assert.equal(state.clusters.value[0].signature, 'sig-1')
  assert.equal(state.analysis.value.ai_coverage, 1)
  await state.requestSuggestion({ ...state.clusters.value[0], ai_suggestion: null })
  assert.deepEqual(h.calls.suggestion, [[41, 'sig-1']])
  assert.equal(state.suggestingSignature.value, '')

  state.openReview(state.clusters.value[0])
  assert.equal(state.reviewForm.value.category, 'PRODUCT')
  state.reviewForm.value.category = 'TEST'
  state.reviewForm.value.note = 'Confirmed locator behavior.'
  await state.saveReview()

  assert.deepEqual(plain(h.calls.review), [[41, {
    signature: 'sig-1',
    category: 'TEST',
    note: 'Confirmed locator behavior.',
  }]])
  assert.equal(state.saving.value, false)
  assert.equal(state.dialogVisible.value, false)
})

test('FailureReview fences stale job analysis responses', async t => {
  const first = deferred()
  const h = await failureReviewHarness(t, {
    getAnalysis: id => id === 1 ? first.promise : Promise.resolve({ data: { ...analysis(2), clusters: [{ ...cluster, signature: 'sig-2' }] } }),
  })
  const state = h.state
  state.jobId.value = 1
  const stale = state.load()
  state.jobId.value = 2
  await state.load()
  first.resolve({ data: analysis(1) })
  await stale
  assert.equal(state.loadedJob.value.id, 2)
  assert.equal(state.clusters.value[0].signature, 'sig-2')
})

test('FailureReview blocks suggestion and save actions for read-only project access', async t => {
  const h = await failureReviewHarness(t, { canWrite: false })
  const state = h.state
  state.jobId.value = 41
  await state.load()
  await state.requestSuggestion(state.clusters.value[0])
  state.openReview(state.clusters.value[0])
  await state.saveReview()
  assert.equal(state.currentJobCanWrite.value, false)
  assert.deepEqual(plain(h.calls.suggestion), [])
  assert.deepEqual(plain(h.calls.review), [])
  assert.equal(state.dialogVisible.value, false)
})

test('FailureReview pages a large cluster and submits one-case feedback with its exact case_key', async t => {
  const requests = []
  const largeCluster = { ...cluster, case_count: 5001, cases: Array.from({ length: 5000 }, (_, index) => `case-${index + 1}`) }
  const h = await failureReviewHarness(t, {
    getAnalysis: async id => ({ data: { ...analysis(id), failure_case_count: 5001, clusters: [largeCluster] } }),
    getCases: async (id, params) => {
      requests.push([id, { ...params }])
      return { data: params.page === 251 ? { count: 5001, results: ['case-5001'] } : { count: 5001, results: ['case-1', 'case-2'] } }
    },
  })
  const state = h.state
  state.jobId.value = 41
  await state.load()
  const row = state.clusters.value[0]
  await state.loadFailureCases(row, 251)
  assert.deepEqual([state.caseCount.value, state.caseKeys.value, state.casePage.value], [5001, ['case-5001'], 251])
  assert.deepEqual(requests, [[41, { signature: 'sig-1', page: 251, page_size: 20 }]])

  state.openCaseReview(row, 'case-5001')
  state.reviewForm.value.category = 'TEST'
  state.reviewForm.value.note = 'Checked this case only.'
  await state.saveReview()
  assert.deepEqual(plain(h.calls.review), [[41, {
    signature: 'sig-1',
    case_key: 'case-5001',
    category: 'TEST',
    note: 'Checked this case only.',
  }]])
})

test('FailureReview discards a case-key page after switching jobs', async t => {
  const stale = deferred()
  const h = await failureReviewHarness(t, {
    getCases: (id, params) => id === 41 ? stale.promise : Promise.resolve({ data: { count: 1, results: ['job-42-case'] } }),
  })
  const state = h.state
  state.jobId.value = 41
  await state.load()
  const oldPage = state.loadFailureCases(state.clusters.value[0], 1)
  state.jobId.value = 42
  await state.load()
  stale.resolve({ data: { count: 1, results: ['late-job-41-case'] } })
  await oldPage
  assert.deepEqual(plain([state.loadedJob.value.id, state.caseCluster.value, state.caseKeys.value]), [42, null, []])
})

test('single-case review endpoint and bilingual labels are present', async () => {
  const [api, english, chinese] = await Promise.all([
    readFile(new URL('../src/api/executions.js', import.meta.url), 'utf8'),
    readFile(new URL('../src/locales/lang/en/execution.js', import.meta.url), 'utf8'),
    readFile(new URL('../src/locales/lang/zh-cn/execution.js', import.meta.url), 'utf8'),
  ])
  assert.match(api, /getExecutionFailureCases = \(id, params = \{\}\) => api\.get/)
  assert.ok(api.includes('/executions/jobs/${id}/failure-cases/'))
  assert.match(api, /failure-cases\/`, \{ params \}\)/)
  for (const key of ['reviewSingleCase', 'caseKeysLoadFailed', 'caseKeysEmpty']) {
    assert.match(english, new RegExp(`${key}:`))
    assert.match(chinese, new RegExp(`${key}:`))
  }
})
