<template>
  <details class="impact-workbench" open>
    <summary>{{ $t('requirementAnalysis.impactPanelTitle') }}</summary>
    <p class="panel-hint">{{ $t('requirementAnalysis.impactPanelHint') }}</p>

    <div class="impact-controls">
      <label>
        {{ $t('requirementAnalysis.impactProject') }}
        <select v-model="projectId" @change="loadProjectData">
          <option value="">{{ $t('requirementAnalysis.selectProject') }}</option>
          <option v-for="project in projects" :key="project.id" :value="String(project.id)">{{ project.name }}</option>
        </select>
      </label>
      <label>
        {{ $t('requirementAnalysis.impactBeforeDocument') }}
        <select v-model="beforeDocumentId" :disabled="!sources.length" @change="clearComparison">
          <option value="">{{ $t('requirementAnalysis.impactSelectDocument') }}</option>
          <option v-for="document in sources" :key="`before-${document.id}`" :value="String(document.id)" :disabled="!document.has_text">
            {{ document.title }}{{ document.has_text ? '' : ` · ${$t('requirementAnalysis.impactNoText')}` }}
          </option>
        </select>
      </label>
      <label>
        {{ $t('requirementAnalysis.impactAfterDocument') }}
        <select v-model="afterDocumentId" :disabled="!sources.length" @change="clearComparison">
          <option value="">{{ $t('requirementAnalysis.impactSelectDocument') }}</option>
          <option v-for="document in sources" :key="`after-${document.id}`" :value="String(document.id)" :disabled="!document.has_text">
            {{ document.title }}{{ document.has_text ? '' : ` · ${$t('requirementAnalysis.impactNoText')}` }}
          </option>
        </select>
      </label>
      <button class="button primary" type="button" :disabled="!canCompare || comparing" @click="compare">
        {{ $t(comparing ? 'requirementAnalysis.impactComparing' : 'requirementAnalysis.impactCompare') }}
      </button>
      <button v-if="result" class="button secondary" type="button" :disabled="draftSaving" @click="saveDraft">
        {{ $t(draftSaving ? 'requirementAnalysis.impactDraftSaving' : 'requirementAnalysis.impactSaveDraft') }}
      </button>
      <button v-if="projectId" class="button secondary" type="button" :disabled="qualityLoading" @click="loadQuality()">
        {{ $t('requirementAnalysis.impactRefreshQuality') }}
      </button>
    </div>

    <p v-if="sourcesLoading" class="panel-state" role="status">{{ $t('requirementAnalysis.impactLoadingSources') }}</p>
    <p v-else-if="sourcesError" class="panel-error" role="alert">{{ sourcesError }} <button type="button" @click="loadProjectData">{{ $t('requirementAnalysis.retryLoad') }}</button></p>
    <p v-if="compareError" class="panel-error" role="alert">{{ compareError }}</p>
    <p v-if="draftError" class="panel-error" role="alert">{{ draftError }}</p>
    <p v-if="draftSuccess" class="panel-state" role="status">{{ draftSuccess }}</p>
    <p v-if="qualityError" class="panel-error" role="alert">{{ qualityError }}</p>

    <section v-if="result" class="impact-results" aria-live="polite">
      <h3>{{ $t('requirementAnalysis.impactResultTitle') }}</h3>
      <p>{{ result.documents.before.title }} → {{ result.documents.after.title }}</p>
      <p>{{ $t('requirementAnalysis.impactChangeSummary', { added: result.difference.added_count, removed: result.difference.removed_count }) }}</p>
      <p v-if="result.difference.truncated" class="panel-hint">{{ $t('requirementAnalysis.impactDiffTruncated') }}</p>
      <div class="impact-columns">
        <section>
          <h4>{{ $t('requirementAnalysis.impactAdded') }}</h4>
          <ul v-if="result.difference.added.length"><li v-for="(line, index) in result.difference.added" :key="`add-${index}`">{{ line }}</li></ul>
          <p v-else class="panel-state">{{ $t('requirementAnalysis.impactNoChanges') }}</p>
        </section>
        <section>
          <h4>{{ $t('requirementAnalysis.impactRemoved') }}</h4>
          <ul v-if="result.difference.removed.length"><li v-for="(line, index) in result.difference.removed" :key="`remove-${index}`">{{ line }}</li></ul>
          <p v-else class="panel-state">{{ $t('requirementAnalysis.impactNoChanges') }}</p>
        </section>
      </div>

      <section v-if="result.manual_links && result.execution_links" class="impact-case-group">
        <h4>{{ $t('requirementAnalysis.impactTraceLinks', { cases: result.manual_links.total, jobs: result.execution_links.total }) }}</h4>
        <p class="panel-hint">{{ $t('requirementAnalysis.impactTraceNote') }}</p>
        <ul>
          <li v-for="item in result.manual_links.items" :key="`case-${item.id}`">
            <router-link :to="{ name: 'TestCaseDetail', params: { id: item.id } }">#{{ item.id }} · {{ item.title }}</router-link>
          </li>
          <li v-for="job in result.execution_links.items" :key="`job-${job.id}`">
            <router-link :to="{ name: 'ExecutionEvidenceExplorer', query: { project: result.project.id, job: job.id } }">Job #{{ job.id }} · {{ job.source_type }} · {{ job.status }}</router-link>
          </li>
        </ul>
      </section>

      <section class="impact-case-group">
        <h4>{{ $t('requirementAnalysis.impactLinkedCases') }} · {{ result.explicitly_linked_cases.total }}</h4>
        <p class="panel-hint">{{ $t('requirementAnalysis.impactLinkedBasis') }}</p>
        <ul v-if="result.explicitly_linked_cases.items.length">
          <li v-for="testCase in result.explicitly_linked_cases.items" :key="`linked-${testCase.id}`">
            <strong>{{ testCase.case_id }} · {{ testCase.title }}</strong>
            <span>{{ testCase.document_title }} / {{ testCase.requirement_id }} · {{ testCase.requirement_name }}</span>
          </li>
        </ul>
        <p v-else class="panel-state">{{ $t('requirementAnalysis.impactNoLinkedCases') }}</p>
      </section>

      <section class="impact-case-group">
        <h4>{{ $t('requirementAnalysis.impactCandidateCases') }} · {{ result.candidate_cases.total }}</h4>
        <p class="panel-hint">{{ result.candidate_cases.basis }}</p>
        <ul v-if="result.candidate_cases.items.length">
          <li v-for="testCase in result.candidate_cases.items" :key="`candidate-${testCase.id}`">
            <strong>{{ testCase.external_ref }} · {{ testCase.title }}</strong>
            <span>{{ $t('requirementAnalysis.impactHeuristicMatch', { score: testCase.match_percent }) }}</span>
            <small>{{ testCase.matched_change_lines.join(' · ') }}</small>
          </li>
        </ul>
        <p v-else class="panel-state">{{ $t('requirementAnalysis.impactNoCandidateCases') }}</p>
        <p v-if="result.candidate_cases.truncated" class="panel-hint">{{ $t('requirementAnalysis.impactCandidateTruncated') }}</p>
      </section>

      <section class="impact-case-group">
        <h4>{{ $t('requirementAnalysis.impactSuggestions') }}</h4>
        <ul v-if="result.suggestions.length">
          <li v-for="suggestion in result.suggestions" :key="suggestion.kind">
            <strong>{{ $t(`requirementAnalysis.impactSuggestion${suggestion.kind}`) }}</strong>
            <span>{{ suggestion.recommendation }}</span>
            <small>{{ suggestion.evidence.join(' · ') }}</small>
          </li>
        </ul>
        <p v-else class="panel-state">{{ $t('requirementAnalysis.impactNoRuleSuggestion') }}</p>
      </section>

      <section class="review-draft">
        <h4>{{ $t('requirementAnalysis.impactReviewDraft') }}</h4>
        <p>{{ result.review_draft.summary }}</p>
        <ul v-if="result.review_draft.change_items.length" class="draft-change-list">
          <li v-for="(item, index) in result.review_draft.change_items" :key="`draft-${item.kind}-${index}`">
            <strong>{{ $t(item.kind === 'added' ? 'requirementAnalysis.impactAdded' : 'requirementAnalysis.impactRemoved') }}:</strong>
            {{ item.text }}
            <small v-if="item.candidate_case_ids.length">{{ $t('requirementAnalysis.impactSuggestedCaseIds') }}: {{ item.candidate_case_ids.join(', ') }}</small>
          </li>
        </ul>
        <p>{{ $t('requirementAnalysis.impactPlanLinkedIds') }}: {{ result.review_draft.regression_plan.explicitly_linked_generated_case_ids.join(', ') || '—' }}</p>
        <p>{{ $t('requirementAnalysis.impactPlanCandidateIds') }}: {{ result.review_draft.regression_plan.candidate_project_case_ids.join(', ') || '—' }}</p>
        <ol><li v-for="step in result.review_draft.regression_plan.steps" :key="step">{{ step }}</li></ol>
        <p class="panel-hint">{{ $t('requirementAnalysis.impactDraftNeedsReview') }}</p>
      </section>
    </section>

    <section v-if="projectId" class="saved-impact-drafts" aria-live="polite">
      <h3>{{ $t('requirementAnalysis.impactSavedDrafts') }}</h3>
      <div class="draft-list-controls">
        <label>
          {{ $t('requirementAnalysis.impactDraftStatusFilter') }}
          <select v-model="draftStatus" @change="changeDraftStatus">
            <option value="">{{ $t('requirementAnalysis.impactDraftStatus.all') }}</option>
            <option v-for="status in ['pending', 'approved', 'rejected']" :key="status" :value="status">
              {{ $t(`requirementAnalysis.impactDraftStatus.${status}`) }}
            </option>
          </select>
        </label>
      </div>
      <p v-if="draftLoadError" class="panel-error" role="alert">{{ $t('requirementAnalysis.impactDraftLoadFailed') }} <button type="button" @click="loadImpactDrafts()">{{ $t('requirementAnalysis.retryLoad') }}</button></p>
      <p v-else-if="draftsLoading" class="panel-state" role="status">{{ $t('requirementAnalysis.impactLoadingDrafts') }}</p>
      <p v-else-if="!drafts.length" class="panel-state">{{ $t('requirementAnalysis.impactNoSavedDrafts') }}</p>
      <article v-for="draft in drafts" :key="draft.id" class="saved-impact-draft">
        <h4>{{ draft.before_document.title }} → {{ draft.after_document.title }}</h4>
        <p>{{ $t(`requirementAnalysis.impactDraftStatus.${draft.status}`) }} · {{ draft.review_draft?.summary || '' }}</p>
        <p class="panel-hint">{{ $t('requirementAnalysis.impactDraftAudit', { creator: draft.created_by, decider: draft.decided_by || '—' }) }}</p>
        <p v-if="draft.decision_reason">{{ $t('requirementAnalysis.impactDecisionReason') }}: {{ draft.decision_reason }}</p>
        <p class="panel-hint">{{ $t('requirementAnalysis.impactDraftBasis') }}: {{ draft.basis?.before_text_sha256 || '—' }} / {{ draft.basis?.after_text_sha256 || '—' }}</p>
        <details class="draft-frozen-evidence" open>
          <summary>{{ $t('requirementAnalysis.impactFrozenEvidence') }}</summary>
          <section>
            <h5>{{ $t('requirementAnalysis.impactAdded') }} / {{ $t('requirementAnalysis.impactRemoved') }}</h5>
            <p>{{ $t('requirementAnalysis.impactChangeSummary', { added: draft.difference?.added_count || 0, removed: draft.difference?.removed_count || 0 }) }}</p>
            <ul><li v-for="(line, index) in draft.difference?.added || []" :key="`draft-added-${draft.id}-${index}`">+ {{ line }}</li></ul>
            <ul><li v-for="(line, index) in draft.difference?.removed || []" :key="`draft-removed-${draft.id}-${index}`">− {{ line }}</li></ul>
          </section>
          <section>
            <h5>{{ $t('requirementAnalysis.impactCandidateCases') }} · {{ draft.candidate_cases?.total || 0 }}</h5>
            <p class="panel-hint">{{ draft.candidate_cases?.basis || '' }}</p>
            <ul><li v-for="item in draft.candidate_cases?.items || []" :key="`draft-candidate-${draft.id}-${item.id}`">{{ item.external_ref }} · {{ item.title }} · {{ item.match_percent }}%</li></ul>
          </section>
          <section>
            <h5>{{ $t('requirementAnalysis.impactFrozenManualLinks') }} · {{ draft.manual_links?.total || 0 }}</h5>
            <ul><li v-for="item in draft.manual_links?.items || []" :key="`draft-manual-${draft.id}-${item.id}`">#{{ item.id }} · {{ item.title }}</li></ul>
          </section>
          <section>
            <h5>{{ $t('requirementAnalysis.impactFrozenExecutionLinks') }} · {{ draft.execution_links?.total || 0 }}</h5>
            <ul><li v-for="item in draft.execution_links?.items || []" :key="`draft-execution-${draft.id}-${item.id}`">Job #{{ item.id }} · {{ item.source_type }} · {{ item.status }}</li></ul>
          </section>
          <section>
            <h5>{{ $t('requirementAnalysis.impactLinkedCases') }} · {{ draft.explicitly_linked_cases?.total || 0 }}</h5>
            <ul><li v-for="item in draft.explicitly_linked_cases?.items || []" :key="`draft-linked-${draft.id}-${item.id}`">{{ item.case_id }} · {{ item.title }} · {{ item.document_title }} / {{ item.requirement_id }} · {{ item.requirement_name }}</li></ul>
          </section>
          <section>
            <h5>{{ $t('requirementAnalysis.impactSuggestions') }}</h5>
            <ul><li v-for="(suggestion, index) in draft.suggestions || []" :key="`draft-suggestion-${draft.id}-${index}`"><strong>{{ $t(`requirementAnalysis.impactSuggestion${suggestion.kind}`) }}</strong> · {{ suggestion.recommendation }} · {{ (suggestion.evidence || []).join(' · ') }}</li></ul>
          </section>
          <section>
            <h5>{{ $t('requirementAnalysis.impactRegressionPlan') }}</h5>
            <p>{{ $t('requirementAnalysis.impactPlanLinkedIds') }}: {{ (draft.review_draft?.regression_plan?.explicitly_linked_generated_case_ids || []).join(', ') || '—' }}</p>
            <p>{{ $t('requirementAnalysis.impactPlanCandidateIds') }}: {{ (draft.review_draft?.regression_plan?.candidate_project_case_ids || []).join(', ') || '—' }}</p>
            <ol><li v-for="(step, index) in draft.review_draft?.regression_plan?.steps || []" :key="`draft-step-${draft.id}-${index}`">{{ step }}</li></ol>
          </section>
        </details>
        <label v-if="draft.can_decide" class="draft-reason">
          {{ $t('requirementAnalysis.impactDecisionReason') }}
          <textarea v-model="draftReasons[draft.id]" rows="2" maxlength="4000" />
        </label>
        <div v-if="draft.can_decide" class="draft-actions">
          <button class="button primary" type="button" :disabled="draftsLoading || decisionBusyId !== null" @click="decideDraft(draft, 'approved')">
            {{ $t('requirementAnalysis.impactApproveDraft') }}
          </button>
          <button class="button secondary" type="button" :disabled="draftsLoading || decisionBusyId !== null" @click="decideDraft(draft, 'rejected')">
            {{ $t('requirementAnalysis.impactRejectDraft') }}
          </button>
        </div>
      </article>
      <div v-if="draftCount > draftPageSize" class="draft-pagination">
        <span>{{ $t('requirementAnalysis.impactDraftCount', { count: draftCount }) }}</span>
        <button type="button" :disabled="draftPage <= 1 || draftsLoading" @click="changeDraftPage(draftPage - 1)">{{ $t('requirementAnalysis.previousPage') }}</button>
        <span>{{ draftPage }} / {{ Math.ceil(draftCount / draftPageSize) }}</span>
        <button type="button" :disabled="draftPage >= Math.ceil(draftCount / draftPageSize) || draftsLoading" @click="changeDraftPage(draftPage + 1)">{{ $t('requirementAnalysis.nextPage') }}</button>
        <select v-model.number="draftPageSize" :disabled="draftsLoading" @change="changeDraftPageSize">
          <option :value="10">10</option><option :value="20">20</option><option :value="50">50</option>
        </select>
      </div>
    </section>

    <section class="quality-results" aria-live="polite">
      <h3>{{ $t('requirementAnalysis.qualityTitle') }}</h3>
      <p v-if="!projectId" class="panel-state">{{ $t('requirementAnalysis.qualitySelectProject') }}</p>
      <p v-else-if="qualityLoading" class="panel-state" role="status">{{ $t('requirementAnalysis.qualityLoading') }}</p>
      <template v-else-if="quality">
        <p>{{ $t('requirementAnalysis.qualityTaskSummary', quality.task_counts) }}</p>
        <dl class="quality-metrics">
          <div v-for="item in qualityRows" :key="item.key">
            <dt>{{ $t(`requirementAnalysis.qualityMetric.${item.key}`) }}</dt>
            <dd>{{ metricValue(item.metric) }}</dd>
            <small>{{ item.metric.reason || item.metric.basis }}</small>
          </div>
        </dl>
        <p class="panel-hint">{{ $t('requirementAnalysis.qualityMetricHint') }}</p>
      </template>
      <section v-if="quality?.lifecycle" class="lifecycle-results">
        <h4>{{ $t('requirementAnalysis.qualityLifecycleTitle') }}</h4>
        <p class="panel-hint">{{ quality.lifecycle.basis }}</p>
        <p v-if="quality.lifecycle.truncated" class="panel-hint">{{ $t('requirementAnalysis.qualityLifecycleTruncated') }}</p>
        <ul v-if="quality.lifecycle.items.length" class="lifecycle-list">
          <li v-for="item in quality.lifecycle.items" :key="`${item.generation_task_id}-${item.generated_case_id}`">
            <strong>{{ item.generation_task_id }} · {{ item.generated_case_id }} → #{{ item.saved_test_case_id }}</strong>
            <span>{{ $t(`requirementAnalysis.qualityRetention.${item.retention_state}`) }}<template v-if="item.saved_case"> · {{ item.saved_case.external_ref }} · {{ item.saved_case.title }}</template></span>
            <span v-if="item.modified_after_adoption">{{ $t('requirementAnalysis.qualityModifiedEvidence') }}</span>
            <span v-for="run in item.executions" :key="`${run.id}-${run.run_case_id || ''}`" class="lifecycle-detail">
              {{ $t('requirementAnalysis.qualityExecutionEvidence') }} · {{ run.test_run_id || `run case ${run.run_case_id}` }} · {{ run.status }} · {{ run.executed_at || '—' }}
            </span>
            <span v-for="defect in item.linked_defects" :key="defect.id" class="lifecycle-detail">
              {{ $t('requirementAnalysis.qualityLinkedDefect') }} · {{ defect.code || `#${defect.id}` }} · {{ defect.title }} · {{ defect.status }}
            </span>
            <small v-for="event in item.events" :key="event.id" class="lifecycle-detail">
              {{ $t(`requirementAnalysis.qualityEventType.${event.type}`) }} · {{ event.occurred_at }} · {{ event.changed_fields.join(', ') }}
            </small>
            <small>{{ $t('requirementAnalysis.qualityAdoptedAt') }}: {{ item.adopted_at }}</small>
          </li>
        </ul>
        <p v-else class="panel-state">{{ $t('requirementAnalysis.qualityNoLifecycle') }}</p>
      </section>
    </section>
  </details>
</template>

<script>
import {
  compareRequirementImpact,
  createRequirementImpactDraft,
  decideRequirementImpactDraft,
  getGenerationQuality,
  getRequirementImpactDrafts,
  getRequirementImpactSources,
} from '@/api/requirement-analysis'

function responseError(error, fallback) {
  const data = error?.response?.data
  if (data && typeof data === 'object') {
    const messages = Object.values(data).flat().filter(value => typeof value === 'string')
    if (messages.length) return messages.join('\n')
  }
  return error?.message || fallback
}

export default {
  name: 'RequirementImpactPanel',
  props: {
    projects: { type: Array, default: () => [] },
  },
  data() {
    return {
      projectId: '',
      sources: [],
      beforeDocumentId: '',
      afterDocumentId: '',
      result: null,
      quality: null,
      drafts: [],
      draftReasons: {},
      draftPage: 1,
      draftPageSize: 20,
      draftCount: 0,
      draftStatus: '',
      draftsRequestRevision: 0,
      draftLoadError: false,
      sourcesLoading: false,
      draftsLoading: false,
      qualityLoading: false,
      comparing: false,
      draftSaving: false,
      decisionBusyId: null,
      sourcesError: '',
      qualityError: '',
      compareError: '',
      draftError: '',
      draftSuccess: '',
      requestRevision: 0,
    }
  },
  computed: {
    canCompare() {
      return Boolean(this.projectId && this.beforeDocumentId && this.afterDocumentId && this.beforeDocumentId !== this.afterDocumentId)
    },
    qualityRows() {
      if (!this.quality?.metrics) return []
      return Object.entries(this.quality.metrics).map(([key, metric]) => ({ key, metric }))
    },
  },
  methods: {
    clearComparison() {
      this.result = null
      this.compareError = ''
      this.draftError = ''
      this.draftSuccess = ''
    },
    async loadProjectData() {
      const revision = ++this.requestRevision
      this.sources = []
      this.result = null
      this.quality = null
      this.drafts = []
      this.draftReasons = {}
      this.draftPage = 1
      this.draftCount = 0
      this.draftLoadError = false
      this.beforeDocumentId = ''
      this.afterDocumentId = ''
      this.sourcesError = ''
      this.compareError = ''
      this.qualityError = ''
      this.draftError = ''
      this.draftSuccess = ''
      this.comparing = false
      this.draftSaving = false
      this.decisionBusyId = null
      this.sourcesLoading = false
      this.draftsLoading = false
      this.qualityLoading = false
      if (!this.projectId) return
      const quality = this.loadQuality(revision)
      const drafts = this.loadImpactDrafts(revision)
      this.sourcesLoading = true
      try {
        const { data } = await getRequirementImpactSources(this.projectId)
        if (revision !== this.requestRevision) return
        this.sources = Array.isArray(data.documents) ? data.documents : []
        const usable = this.sources.filter(document => document.has_text)
        // The API sorts newest first. Never suggest a backwards diff.
        if (usable.length) this.beforeDocumentId = String((usable[1] || usable[0]).id)
        if (usable.length > 1) this.afterDocumentId = String(usable[0].id)
      } catch (error) {
        if (revision === this.requestRevision) this.sourcesError = responseError(error, 'Unable to load requirement documents.')
      } finally {
        if (revision === this.requestRevision) this.sourcesLoading = false
      }
      await Promise.all([quality, drafts])
    },
    async loadImpactDrafts(revision = this.requestRevision) {
      const requestId = ++this.draftsRequestRevision
      const projectId = this.projectId
      const page = this.draftPage
      const pageSize = this.draftPageSize
      const status = this.draftStatus
      const isCurrent = () => revision === this.requestRevision
        && requestId === this.draftsRequestRevision
        && String(projectId) === String(this.projectId)
        && page === this.draftPage
        && pageSize === this.draftPageSize
        && status === this.draftStatus
      if (!projectId) {
        this.drafts = []
        this.draftCount = 0
        this.draftsLoading = false
        return
      }
      this.draftsLoading = true
      this.drafts = []
      if (this.draftLoadError) this.draftError = ''
      this.draftLoadError = false
      try {
        const { data } = await getRequirementImpactDrafts(projectId, { page, page_size: pageSize, status })
        if (!isCurrent()) return
        this.drafts = Array.isArray(data.items) ? data.items : []
        this.draftCount = Number(data.count ?? this.drafts.length)
        const lastPage = Math.max(1, Math.ceil(this.draftCount / pageSize))
        if (page > lastPage) {
          this.draftPage = lastPage
          return this.loadImpactDrafts(revision)
        }
      } catch (error) {
        if (isCurrent()) {
          this.drafts = []
          this.draftCount = 0
          this.draftLoadError = true
          this.draftError = responseError(error, 'Unable to load saved impact drafts.')
        }
      } finally {
        if (isCurrent()) this.draftsLoading = false
      }
    },
    changeDraftStatus() {
      this.draftPage = 1
      return this.loadImpactDrafts()
    },
    changeDraftPage(page) {
      if (page < 1 || page > Math.max(1, Math.ceil(this.draftCount / this.draftPageSize)) || page === this.draftPage) return
      this.draftPage = page
      return this.loadImpactDrafts()
    },
    changeDraftPageSize(pageSize) {
      const nextPageSize = Number(pageSize)
      if (![10, 20, 50].includes(nextPageSize)) return
      this.draftPageSize = nextPageSize
      this.draftPage = 1
      return this.loadImpactDrafts()
    },
    async compare() {
      if (!this.canCompare || this.comparing) return
      const revision = this.requestRevision
      const projectId = this.projectId
      const beforeDocumentId = this.beforeDocumentId
      const afterDocumentId = this.afterDocumentId
      this.comparing = true
      this.clearComparison()
      try {
        const { data } = await compareRequirementImpact({
          project_id: Number(projectId),
          before_document_id: Number(beforeDocumentId),
          after_document_id: Number(afterDocumentId),
        })
        if (revision === this.requestRevision && projectId === this.projectId && beforeDocumentId === this.beforeDocumentId && afterDocumentId === this.afterDocumentId) this.result = data
      } catch (error) {
        if (revision === this.requestRevision && beforeDocumentId === this.beforeDocumentId && afterDocumentId === this.afterDocumentId) this.compareError = responseError(error, 'Unable to compare requirement documents.')
      } finally {
        if (revision === this.requestRevision) this.comparing = false
      }
    },
    async saveDraft() {
      if (!this.result || !this.projectId || this.draftSaving) return
      const revision = this.requestRevision
      const projectId = this.projectId
      const beforeDocumentId = this.beforeDocumentId
      const afterDocumentId = this.afterDocumentId
      const request = {
        project_id: Number(projectId),
        before_document_id: Number(beforeDocumentId),
        after_document_id: Number(afterDocumentId),
      }
      const isCurrent = () => revision === this.requestRevision && String(projectId) === String(this.projectId)
      this.draftSaving = true
      this.draftError = ''
      this.draftSuccess = ''
      try {
        await createRequirementImpactDraft(request)
        if (!isCurrent()) return
        this.draftSuccess = this.$t('requirementAnalysis.impactDraftSaved')
        await this.loadImpactDrafts(revision)
      } catch (error) {
        if (isCurrent()) this.draftError = responseError(error, 'Unable to save impact draft.')
      } finally {
        if (isCurrent()) this.draftSaving = false
      }
    },
    async decideDraft(draft, decision) {
      const draftId = draft?.id
      const projectId = this.projectId
      const revision = this.requestRevision
      const listRequestRevision = this.draftsRequestRevision
      const listedDraft = this.drafts.find(item => String(item.id) === String(draftId))
      if (!listedDraft?.can_decide || this.draftsLoading || this.decisionBusyId !== null || !projectId) return
      const reason = String(this.draftReasons[draftId] || '').trim()
      if (!reason) {
        this.draftError = this.$t('requirementAnalysis.impactDecisionReasonRequired')
        return
      }
      const isCurrent = () => revision === this.requestRevision
        && listRequestRevision === this.draftsRequestRevision
        && String(projectId) === String(this.projectId)
        && this.drafts.some(item => String(item.id) === String(draftId) && item.can_decide)
      this.decisionBusyId = draftId
      this.draftError = ''
      this.draftSuccess = ''
      try {
        const { data } = await decideRequirementImpactDraft(draftId, { decision, reason })
        if (!isCurrent()) return
        this.draftSuccess = this.$t(`requirementAnalysis.impactDraftStatus.${data.status}`)
        await this.loadImpactDrafts(revision)
      } catch (error) {
        if (isCurrent()) this.draftError = responseError(error, 'Unable to decide impact draft.')
      } finally {
        if (revision === this.requestRevision && String(projectId) === String(this.projectId)) this.decisionBusyId = null
      }
    },
    async loadQuality(revision = this.requestRevision) {
      if (!this.projectId) return
      this.qualityLoading = true
      this.quality = null
      this.qualityError = ''
      try {
        const { data } = await getGenerationQuality(this.projectId)
        if (revision === this.requestRevision) this.quality = data
      } catch (error) {
        if (revision === this.requestRevision) this.qualityError = responseError(error, 'Unable to load generation quality data.')
      } finally {
        if (revision === this.requestRevision) this.qualityLoading = false
      }
    },
    metricValue(metric) {
      if (!metric?.known || metric.value === null || metric.value === undefined) return this.$t('requirementAnalysis.qualityUnknown')
      const suffix = metric.coverage === 'partial' ? ` · ${this.$t('requirementAnalysis.qualityPartial')}` : ''
      return `${metric.value}${suffix}`
    },
  },
}
</script>

<style scoped>
.impact-workbench { margin: 1rem 0 1.5rem; padding: 1rem 1.25rem; border: 1px solid var(--el-border-color, #dcdfe6); border-radius: 12px; background: var(--el-bg-color, #fff); }
.impact-workbench > summary { cursor: pointer; font-size: 1.1rem; font-weight: 700; }
.panel-hint, .panel-state, .quality-metrics small { color: var(--el-text-color-secondary, #606266); font-size: .9rem; }
.panel-error { color: var(--el-color-danger, #f56c6c); }
.impact-controls { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); align-items: end; gap: .75rem; margin: 1rem 0; }
.impact-controls label { display: grid; gap: .35rem; font-weight: 600; }
.impact-controls select { width: 100%; min-height: 2.4rem; padding: .4rem; border: 1px solid var(--el-border-color, #dcdfe6); border-radius: 6px; background: var(--el-bg-color, #fff); }
.impact-results, .quality-results { margin-top: 1.25rem; padding-top: 1rem; border-top: 1px solid var(--el-border-color-lighter, #ebeef5); }
.impact-columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 1rem; }
.impact-case-group, .review-draft, .saved-impact-drafts { margin-top: 1rem; }
.saved-impact-draft { margin: .75rem 0; padding: .8rem; border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 8px; }
.draft-list-controls { display: flex; justify-content: flex-end; margin: .5rem 0; }
.draft-list-controls label { display: flex; align-items: center; gap: .5rem; }
.draft-list-controls select { min-height: 2rem; padding: .25rem .45rem; border: 1px solid var(--el-border-color, #dcdfe6); border-radius: 6px; background: var(--el-bg-color, #fff); }
.draft-frozen-evidence { margin: .75rem 0; padding: .6rem; border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 6px; }
.draft-frozen-evidence > summary { cursor: pointer; font-weight: 700; }
.draft-frozen-evidence section { margin-top: .65rem; padding-top: .5rem; border-top: 1px solid var(--el-border-color-lighter, #ebeef5); }
.draft-frozen-evidence h5 { margin: .25rem 0; }
.draft-frozen-evidence ul, .draft-frozen-evidence ol { margin: .4rem 0; padding-left: 1.25rem; }
.draft-pagination { display: flex; justify-content: flex-end; align-items: center; gap: .6rem; margin: .75rem 0; }
.draft-reason { display: grid; gap: .35rem; margin: .65rem 0; }
.draft-reason textarea { width: 100%; box-sizing: border-box; padding: .5rem; border: 1px solid var(--el-border-color, #dcdfe6); border-radius: 6px; font: inherit; }
.draft-actions { display: flex; flex-wrap: wrap; gap: .5rem; }
.draft-change-list { display: grid; gap: .45rem; padding-left: 1.25rem; }
.draft-change-list small { display: block; margin-top: .25rem; color: var(--el-text-color-secondary, #606266); }
.impact-case-group ul { display: grid; gap: .6rem; padding-left: 1.25rem; }
.impact-case-group li strong, .impact-case-group li span, .impact-case-group li small { display: block; }
.impact-case-group li small { margin-top: .25rem; color: var(--el-text-color-secondary, #606266); }
.quality-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: .75rem; }
.quality-metrics > div { padding: .75rem; border: 1px solid var(--el-border-color-lighter, #ebeef5); border-radius: 8px; }
.quality-metrics dt { font-weight: 600; }
.quality-metrics dd { margin: .35rem 0; font-size: 1.1rem; }
.quality-metrics small { display: block; line-height: 1.4; }
.lifecycle-results { margin-top: 1rem; }
.lifecycle-list { display: grid; gap: .65rem; padding-left: 1.25rem; }
.lifecycle-list li > * { display: block; margin-top: .2rem; }
.lifecycle-list small { color: var(--el-text-color-secondary, #606266); }
.lifecycle-detail { color: var(--el-text-color-secondary, #606266); font-size: .85rem; }
@media (max-width: 640px) { .impact-workbench { padding: .8rem; } }
</style>
