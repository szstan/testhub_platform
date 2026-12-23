import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { afterEach, test } from 'node:test'
import { loadSfcSetup, deferred } from './helpers/sfc-setup.mjs'

const instances = []
afterEach(() => instances.splice(0).forEach(instance => instance.dispose()))

async function setup(api = {}) {
  const instance = await loadSfcSetup('src/views/requirement-analysis/RequirementImpactPanel.vue', {
    '@/api/requirement-analysis': {
      getRequirementImpactSources: async () => ({ data: { documents: [] } }),
      compareRequirementImpact: async () => ({ data: {} }),
      getRequirementImpactDrafts: async () => ({ data: { items: [], count: 0, page: 1, page_size: 20 } }),
      createRequirementImpactDraft: async () => ({ data: {} }),
      decideRequirementImpactDraft: async () => ({ data: {} }),
      getGenerationQuality: async () => ({ data: { metrics: {}, task_counts: {} } }),
      ...api,
    },
  }, {}, { projects: [{ id: 8, name: 'Accessible project' }] })
  instances.push(instance)
  const state = { ...instance.component.data(), $t: key => key }
  for (const [name, method] of Object.entries(instance.component.methods)) state[name] = method.bind(state)
  for (const [name, getter] of Object.entries(instance.component.computed)) Object.defineProperty(state, name, { get: () => getter.call(state), configurable: true })
  return { instance, state }
}

test('selecting a project loads only its sources and quality facts, then chooses usable document snapshots', async () => {
  const calls = []
  const { state } = await setup({
    getRequirementImpactSources: async id => {
      calls.push(['sources', id])
      return { data: { documents: [
        { id: 13, title: 'After', has_text: true },
        { id: 12, title: 'Before', has_text: true },
        { id: 14, title: 'Empty', has_text: false },
      ] } }
    },
    getRequirementImpactDrafts: async id => {
      calls.push(['drafts', id])
      return { data: { items: [] } }
    },
    getGenerationQuality: async id => {
      calls.push(['quality', id])
      return { data: { task_counts: { total: 0 }, metrics: { executed_cases: { value: null, known: false } } } }
    },
  })
  state.projectId = '8'
  await state.loadProjectData()

  assert.deepEqual(calls, [['quality', '8'], ['drafts', '8'], ['sources', '8']])
  assert.equal(state.beforeDocumentId, '12')
  assert.equal(state.afterDocumentId, '13')
  assert.equal(state.sources.length, 3)
  assert.equal(state.quality.metrics.executed_cases.known, false)
})

test('comparison sends the selected project and document IDs and keeps the draft response for review', async () => {
  const requests = []
  const draft = { review_draft: { status: 'needs_human_review', automatic_asset_changes: false }, suggestions: [] }
  const { state } = await setup({
    compareRequirementImpact: async request => {
      requests.push(request)
      return { data: draft }
    },
  })
  Object.assign(state, { projectId: '4', beforeDocumentId: '21', afterDocumentId: '22' })
  await state.compare()

  assert.deepEqual(JSON.parse(JSON.stringify(requests)), [{ project_id: 4, before_document_id: 21, after_document_id: 22 }])
  assert.equal(state.result, draft)
  assert.equal(state.result.review_draft.automatic_asset_changes, false)
})

test('quality access is independent of source errors, and changing documents invalidates the draft', async () => {
  const { state } = await setup({ getRequirementImpactSources: async () => { throw new Error('offline') } })
  state.projectId = '8'
  await state.loadProjectData()
  assert.ok(state.quality)
  assert.equal(state.sourcesError, 'offline')
  Object.assign(state, { beforeDocumentId: '2', afterDocumentId: '2', result: { stale: true } })
  state.clearComparison()
  assert.equal(state.canCompare, false)
  assert.equal(state.result, null)
  const source = await readFile(new URL('../src/views/requirement-analysis/RequirementImpactPanel.vue', import.meta.url), 'utf8')
  assert.match(source, /@click="loadQuality\(\)"/)
})

test('saving a draft sends only project and selected document IDs and refreshes the review list', async () => {
  const requests = []
  const saved = { id: 19, status: 'pending', can_decide: false, review_draft: { summary: 'server recomputed' } }
  const { state } = await setup({
    createRequirementImpactDraft: async request => {
      requests.push(request)
      return { data: saved }
    },
    getRequirementImpactDrafts: async () => ({ data: { items: [saved], count: 1, page: 1, page_size: 20 } }),
  })
  Object.assign(state, {
    projectId: '8', beforeDocumentId: '12', afterDocumentId: '13',
    result: { review_draft: { summary: 'ignored client copy' } },
  })
  await state.saveDraft()

  assert.deepEqual(JSON.parse(JSON.stringify(requests)), [{ project_id: 8, before_document_id: 12, after_document_id: 13 }])
  assert.equal(state.drafts[0], saved)
  assert.equal(state.draftSuccess, 'requirementAnalysis.impactDraftSaved')
})

test('only server-authorized independent reviewers can submit a decision, with an auditable reason', async () => {
  const requests = []
  const decided = { id: 19, status: 'approved', can_decide: false, decision_reason: 'Reviewed evidence.' }
  const { state } = await setup({
    decideRequirementImpactDraft: async (id, payload) => {
      requests.push([id, payload])
      return { data: decided }
    },
    getRequirementImpactDrafts: async () => ({ data: { items: [decided], count: 1, page: 1, page_size: 20 } }),
  })
  const draft = { id: 19, can_decide: true }
  state.projectId = '8'
  state.draftReasons[19] = 'Reviewed evidence.'
  state.drafts = [draft]
  await state.decideDraft(draft, 'approved')

  assert.deepEqual(JSON.parse(JSON.stringify(requests)), [[19, { decision: 'approved', reason: 'Reviewed evidence.' }]])
  assert.equal(state.drafts[0], decided)
  assert.equal(state.draftSuccess, 'requirementAnalysis.impactDraftStatus.approved')
  assert.equal(state.decisionBusyId, null)
})

test('decision submission rejects a blank audit reason in the UI', async () => {
  const { state } = await setup()
  state.projectId = '8'
  state.drafts = [{ id: 20, can_decide: true }]
  state.draftReasons[20] = '  '
  await state.decideDraft({ id: 20, can_decide: true }, 'rejected')

  assert.equal(state.draftError, 'requirementAnalysis.impactDecisionReasonRequired')
})

test('unknown and partial metrics are rendered as unknown and partial rather than zero', async () => {
  const { state } = await setup()

  assert.equal(state.metricValue({ value: null, known: false }), 'requirementAnalysis.qualityUnknown')
  assert.equal(state.metricValue({ value: 3, known: true, coverage: 'partial' }), '3 · requirementAnalysis.qualityPartial')
})

test('requirement page exposes the panel through its existing route', async () => {
  const instance = await loadSfcSetup('src/views/requirement-analysis/RequirementAnalysisView.vue', {
    '@/utils/api': { default: { get: async () => ({ data: [] }) } },
    '@/stores/user': { useUserStore: () => ({ user: { id: 1 } }) },
    '@/utils/safe-html.js': { renderSafeMarkdown: value => value },
    './RequirementImpactPanel.vue': { default: {} },
    xlsx: { utils: {}, writeFile() {} },
  })
  instances.push(instance)

  const source = await readFile(new URL('../src/views/requirement-analysis/RequirementAnalysisView.vue', import.meta.url), 'utf8')
  assert.equal(instance.component.components.RequirementImpactPanel !== undefined, true)
  assert.match(source, /<RequirementImpactPanel :projects="projects"\s*\/>/)
})

test('saved impact drafts use server paging and filter scopes, ignoring a late page response', async () => {
  const firstPage = deferred()
  const calls = []
  const { state } = await setup({
    getRequirementImpactDrafts: async (projectId, params) => {
      calls.push([projectId, { ...params }])
      if (params.page === 1 && !params.status) return firstPage.promise
      if (params.status === 'approved') return { data: { items: [{ id: 88 }], count: 1, page: 1, page_size: params.page_size } }
      return { data: { items: [{ id: 21 }], count: 21, page: params.page, page_size: params.page_size } }
    },
  })
  state.projectId = '8'
  state.draftCount = 21
  const oldPage = state.loadImpactDrafts()
  await state.changeDraftPage(2)
  assert.deepEqual([state.drafts[0].id, state.draftPage, state.draftCount], [21, 2, 21])
  firstPage.resolve({ data: { items: [{ id: 1 }], count: 21, page: 1, page_size: 20 } })
  await oldPage
  assert.equal(state.drafts[0].id, 21)

  state.draftStatus = 'approved'
  await state.changeDraftStatus()
  assert.deepEqual([state.draftPage, state.draftStatus, state.drafts[0].id], [1, 'approved', 88])
  assert.deepEqual(calls, [
    ['8', { page: 1, page_size: 20, status: '' }],
    ['8', { page: 2, page_size: 20, status: '' }],
    ['8', { page: 1, page_size: 20, status: 'approved' }],
  ])
  const api = await readFile(new URL('../src/api/requirement-analysis.js', import.meta.url), 'utf8')
  assert.match(api, /params = \{ project_id: projectId, page: options\.page \?\? 1, page_size: options\.page_size \?\? 20 \}/)
  assert.match(api, /\['pending', 'approved', 'rejected'\]\.includes\(options\.status\)/)
})

test('an approver sees only each saved draft frozen evidence before deciding', async () => {
  const { state } = await setup()
  state.result = {
    difference: { added: ['current comparison only'], removed: [] },
    candidate_cases: { items: [{ id: 999, title: 'Current candidate' }] },
  }
  state.drafts = [{
    id: 41,
    before_document: { id: 1, title: 'Frozen before' },
    after_document: { id: 2, title: 'Frozen after' },
    status: 'pending',
    can_decide: true,
    created_by: 'author',
    basis: { before_text_sha256: 'frozen-before-hash', after_text_sha256: 'frozen-after-hash' },
    difference: { added_count: 1, removed_count: 1, added: ['saved addition'], removed: ['saved removal'] },
    candidate_cases: { total: 1, basis: 'saved candidate basis', items: [{ id: 7, external_ref: 'TC-7', title: 'Saved candidate', match_percent: 92 }] },
    explicitly_linked_cases: { total: 1, items: [{ id: 8, case_id: 'TC-8', title: 'Saved linked case', document_title: 'Frozen before', requirement_id: 'REQ-8', requirement_name: 'Saved relation' }] },
    manual_links: { total: 1, items: [{ id: 9, title: 'Saved manual link' }] },
    execution_links: { total: 1, items: [{ id: 10, source_type: 'api', status: 'failed' }] },
    suggestions: [{ kind: 'boundary', recommendation: 'Check saved boundary', evidence: ['Saved evidence'] }],
    review_draft: { summary: 'Frozen summary', regression_plan: { explicitly_linked_generated_case_ids: [8], candidate_project_case_ids: [7], steps: ['Run saved regression step'] } },
  }]
  const source = await readFile(new URL('../src/views/requirement-analysis/RequirementImpactPanel.vue', import.meta.url), 'utf8')
  const savedDraftSection = source.split('<section v-if="projectId" class="saved-impact-drafts"')[1]?.split('<section class="quality-results"')[0]
  assert.ok(savedDraftSection)
  for (const evidenceField of ['draft.difference', 'draft.candidate_cases', 'draft.explicitly_linked_cases', 'draft.manual_links', 'draft.execution_links', 'draft.suggestions', 'draft.review_draft?.regression_plan']) {
    assert.ok(savedDraftSection.includes(evidenceField), `${evidenceField} must render from the stored draft`)
  }
  assert.doesNotMatch(savedDraftSection, /result\./)
  assert.ok(savedDraftSection.indexOf('draft-frozen-evidence') < savedDraftSection.indexOf('decideDraft(draft, \'approved\')'))
  assert.match(source, /impactFrozenEvidence/)
  assert.match(source, /impactRegressionPlan/)
  const [english, chinese] = await Promise.all([
    readFile(new URL('../src/locales/lang/en/requirement.js', import.meta.url), 'utf8'),
    readFile(new URL('../src/locales/lang/zh-cn/requirement.js', import.meta.url), 'utf8'),
  ])
  for (const key of ['impactDraftStatusFilter', 'impactFrozenEvidence', 'impactFrozenManualLinks', 'impactFrozenExecutionLinks', 'impactRegressionPlan']) {
    assert.match(english, new RegExp(`${key}:`))
    assert.match(chinese, new RegExp(`${key}:`))
  }
})

test('a failed draft page reports an error and a current retry restores the page', async () => {
  let fail = true
  const { state } = await setup({
    getRequirementImpactDrafts: async () => {
      if (fail) throw new Error('draft page unavailable')
      return { data: { items: [{ id: 101 }], count: 101, page: 2, page_size: 20 } }
    },
  })
  state.projectId = '8'
  state.draftPage = 2
  await state.loadImpactDrafts()
  assert.deepEqual([state.draftLoadError, state.drafts.length], [true, 0])
  fail = false
  await state.loadImpactDrafts()
  assert.deepEqual([state.draftLoadError, state.drafts[0].id, state.draftCount], [false, 101, 101])
})
