import assert from 'node:assert/strict'
import test from 'node:test'
import { loadSfcSetup, plain } from './helpers/sfc-setup.mjs'
import { getBlobApiErrorMessage } from '../src/utils/blob-error-message.mjs'

const icons = { InfoFilled: {}, CircleCheck: {} }

test('single judge displays dimensions and reasoning from score.verdict', async t => {
  const score = {
    final_score: 82,
    llm_score: 80,
    overall_label: 'acceptable',
    verdict: {
      reasoning: 'The answer is mostly supported.',
      dimensions: [{ id: 'accuracy', score: 4, reasoning: 'The key figure matches the reference.' }],
      overall_label: 'acceptable',
      model: 'offline',
      valid_votes: 2,
      failed_votes: 1,
      partial: true,
    },
  }
  const h = await loadSfcSetup('src/views/llm-judge/SingleJudge.vue', {
    '@/api/llm-judge': {
      scoreSingle: async () => ({ data: score }),
      getRubricList: async () => ({ data: [] }),
    },
    '@element-plus/icons-vue': icons,
  })
  t.after(h.dispose)
  h.state.form.question = 'question'
  h.state.form.answer = 'answer'

  await h.state.handleSubmit()

  assert.deepEqual(plain(h.state.dimScores.value), score.verdict.dimensions)
  assert.equal(h.state.llmReasoning.value, score.verdict.reasoning)
  assert.equal(h.state.verdictPartial.value, true)
})

test('single judge keeps legacy verdict compatibility without inventing missing details', async t => {
  const h = await loadSfcSetup('src/views/llm-judge/SingleJudge.vue', {
    '@/api/llm-judge': {
      scoreSingle: async () => ({ data: {} }),
      getRubricList: async () => ({ data: [] }),
    },
    '@element-plus/icons-vue': icons,
  })
  t.after(h.dispose)

  h.state.result.value = {
    llm_verdict: {
      reasoning: 'Legacy reasoning.',
      dimensions: [{ id: 'legacy', score: 3, reasoning: 'Legacy detail.' }],
    },
  }
  assert.equal(h.state.llmReasoning.value, 'Legacy reasoning.')
  assert.deepEqual(plain(h.state.dimScores.value), h.state.result.value.llm_verdict.dimensions)

  h.state.result.value = { final_score: 88, dimension_scores: { accuracy: 4 } }
  assert.deepEqual(plain(h.state.dimScores.value), [])
  assert.equal(h.state.llmReasoning.value, '')
})

test('judge history reads persisted verdict_reasoning and verdict_dimensions', async t => {
  const h = await loadSfcSetup('src/views/llm-judge/HistoryList.vue', {
    '@/api/llm-judge': {
      getRecordList: async () => ({ data: { results: [], count: 0 } }),
      exportJudgeRecords: async () => {},
    },
    '@/utils/blob-error-message.mjs': { getBlobApiErrorMessage },
  })
  t.after(h.dispose)
  h.state.detail.value = {
    verdict_reasoning: 'Persisted overall reasoning.',
    verdict_dimensions: [{
      id: 'relevance', score: 5, passed: null, reasoning: 'Persisted dimension reasoning.',
    }],
  }

  assert.equal(h.state.llmReasoning.value, 'Persisted overall reasoning.')
  assert.deepEqual(plain(h.state.dimScores.value), h.state.detail.value.verdict_dimensions)

  h.state.detail.value = {
    llm_verdict: {
      reasoning: 'Legacy persisted reasoning.',
      dimensions: [{ id: 'legacy', score: 3, reasoning: 'Legacy persisted detail.' }],
    },
  }
  assert.equal(h.state.llmReasoning.value, 'Legacy persisted reasoning.')
  assert.deepEqual(plain(h.state.dimScores.value), h.state.detail.value.llm_verdict.dimensions)
})
