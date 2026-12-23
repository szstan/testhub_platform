<template>
  <div class="failure-review">
    <div class="page-header">
      <div>
        <h1>{{ $t('execution.failureReview.title') }}</h1>
        <p>{{ $t('execution.failureReview.subtitle') }}</p>
      </div>
      <el-button type="primary" :loading="loading" @click="load">{{ $t('common.refresh') }}</el-button>
    </div>

    <el-alert v-if="loadError" type="error" :closable="false" :title="loadError" class="review-message" />
    <el-alert
      v-if="loadedJob && !currentJobCanWrite"
      type="info"
      :closable="false"
      :title="message('execution.failureReview.readOnly', 'This project is read-only for your account; failure feedback cannot be saved.')"
      class="review-message"
    />
    <el-alert
      v-if="analysis && !analysis.ai_available"
      type="info"
      :closable="false"
      :title="aiUnavailableText"
      class="review-message"
    />

    <el-form inline @submit.prevent="load">
      <el-form-item :label="$t('execution.failureReview.jobId')">
        <el-input-number v-model="jobId" :min="1" :controls="false" />
      </el-form-item>
      <el-form-item><el-button type="primary" @click="load">{{ $t('common.search') }}</el-button></el-form-item>
    </el-form>

    <div v-if="analysis" class="metrics-grid">
      <el-card shadow="never"><span>{{ $t('execution.failureReview.reviewCoverage') }}</span><strong>{{ percent(analysis.review_coverage) }}</strong><small>{{ analysis.reviewed_case_count }} / {{ analysis.failure_case_count }}</small></el-card>
      <el-card shadow="never"><span>{{ $t('execution.failureReview.clusterCoverage') }}</span><strong>{{ percent(analysis.cluster_review_coverage) }}</strong><small>{{ analysis.fully_reviewed_cluster_count }} / {{ analysis.cluster_count }}</small></el-card>
      <el-card shadow="never"><span>{{ $t('execution.failureReview.aiCoverage') }}</span><strong>{{ percent(analysis.ai_coverage) }}</strong><small>{{ analysis.ai_suggestion_count }} / {{ analysis.cluster_count }}</small></el-card>
      <el-card shadow="never"><span>{{ $t('execution.failureReview.aiAgreement') }}</span><strong>{{ nullablePercent(analysis.ai_agreement_rate) }}</strong><small>{{ analysis.ai_agreement_count }} / {{ analysis.ai_reviewed_cluster_count }}</small></el-card>
    </div>

    <el-card shadow="never" v-loading="loading">
      <el-table :data="clusters" row-key="signature" :expand-row-keys="caseCluster ? [caseCluster.signature] : []" @expand-change="handleExpandChange">
        <el-table-column prop="category" :label="$t('execution.failureReview.ruleCategory')" width="145" />
        <el-table-column prop="subtype" :label="$t('execution.failureReview.subtype')" width="130" />
        <el-table-column prop="count" :label="$t('execution.failureReview.count')" width="90" />
        <el-table-column prop="case_count" :label="$t('execution.failureReview.cases')" width="90" />
        <el-table-column prop="signature" :label="$t('execution.failureReview.signature')" min-width="190" show-overflow-tooltip />
        <el-table-column :label="$t('execution.failureReview.aiSuggestion')" min-width="210">
          <template #default="scope">
            <div v-if="scope.row.ai_suggestion?.category" class="suggestion-cell">
              <strong>{{ scope.row.ai_suggestion.category }}</strong>
              <span>{{ confidence(scope.row.ai_suggestion.confidence) }}</span>
              <small>{{ scope.row.ai_suggestion.rationale }}</small>
              <el-tag size="small" :type="scope.row.ai_suggestion.status === 'proposed' ? 'warning' : 'info'">{{ scope.row.ai_suggestion.status }}</el-tag>
            </div>
            <span v-else>{{ $t('execution.failureReview.noSuggestion') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('execution.failureReview.humanReview')" min-width="160">
          <template #default="scope">
            <span v-if="scope.row.human_review?.complete">{{ scope.row.human_review.category }}</span>
            <span v-else>{{ $t('execution.failureReview.reviewProgress', { reviewed: scope.row.human_review?.reviewed_case_count || 0, total: scope.row.case_count }) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('execution.failureReview.actions')" width="235" fixed="right">
          <template #default="scope">
            <el-button
              link
              type="primary"
              :loading="suggestingSignature === scope.row.signature"
              :disabled="!currentJobCanWrite || !analysis?.ai_available || Boolean(suggestingSignature) || Boolean(scope.row.ai_suggestion)"
              @click="requestSuggestion(scope.row)"
            >{{ scope.row.ai_suggestion ? $t('execution.failureReview.suggestionReady') : $t('execution.failureReview.suggest') }}</el-button>
            <el-button v-if="scope.row.case_count > 5000" link type="primary" @click="loadFailureCases(scope.row, 1)">{{ $t('execution.failureReview.reviewSingleCase') }}</el-button>
            <el-button v-else link type="primary" :disabled="!currentJobCanWrite" @click="openReview(scope.row)">{{ $t('execution.failureReview.review') }}</el-button>
          </template>
        </el-table-column>
        <el-table-column type="expand">
          <template #default="scope">
            <div class="evidence-details" v-loading="caseLoading">
              <strong>{{ $t('execution.failureReview.caseKeys') }}</strong>
              <el-alert v-if="caseLoadError && caseCluster?.signature === scope.row.signature" type="error" :closable="false" :title="message('execution.failureReview.caseKeysLoadFailed', 'Unable to load case keys.')">
                <el-button link @click="loadFailureCases(scope.row, casePage)">{{ $t('testcase.retry') }}</el-button>
              </el-alert>
              <ul v-else-if="caseCluster?.signature === scope.row.signature && caseKeys.length" class="case-key-list">
                <li v-for="caseKey in caseKeys" :key="caseKey">
                  <el-tag size="small" effect="plain">{{ caseKey }}</el-tag>
                  <el-button link type="primary" :disabled="!currentJobCanWrite" @click="openCaseReview(scope.row, caseKey)">{{ $t('execution.failureReview.reviewSingleCase') }}</el-button>
                </li>
              </ul>
              <p v-else-if="!caseLoading && caseCluster?.signature === scope.row.signature && !caseKeys.length">{{ message('execution.failureReview.caseKeysEmpty', 'No case keys found.') }}</p>
              <el-pagination
                v-if="caseCluster?.signature === scope.row.signature && caseCount > casePageSize"
                :current-page="casePage"
                :page-size="casePageSize"
                :total="caseCount"
                layout="total, prev, pager, next"
                @current-change="loadFailureCases(scope.row, $event)"
              />
              <span class="digest">{{ $t('execution.failureReview.evidenceDigest') }}: {{ scope.row.evidence_digest }}</span>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && !loadError && !clusters.length" :description="$t('execution.failureReview.empty')" />
      <p v-if="clusters.length" class="evidence-note">{{ $t('execution.failureReview.redactedEvidence') }}</p>
    </el-card>

    <el-dialog v-model="dialogVisible" :title="$t('execution.failureReview.dialogTitle')" width="560px">
      <div v-if="activeCluster" class="dialog-evidence">
        <div><strong>{{ $t('execution.failureReview.signature') }}:</strong> {{ activeCluster.signature }}</div>
        <div v-if="activeCaseKey" class="single-case-evidence"><strong>{{ $t('execution.failureReview.caseKey') }}:</strong> {{ activeCaseKey }}</div>
        <div><strong>{{ $t('execution.failureReview.cases') }}:</strong> {{ activeCaseKey ? 1 : activeCluster.case_count }}</div>
        <div><strong>{{ $t('execution.failureReview.ruleCategory') }}:</strong> {{ activeCluster.category }}</div>
        <div v-if="activeCluster.ai_suggestion?.category"><strong>{{ $t('execution.failureReview.aiSuggestion') }}:</strong> {{ activeCluster.ai_suggestion.category }} · {{ confidence(activeCluster.ai_suggestion.confidence) }}</div>
      </div>
      <el-form label-width="140px">
        <el-form-item :label="$t('execution.failureReview.category')">
          <el-select v-model="reviewForm.category">
            <el-option v-for="item in categories" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.failureReview.note')"><el-input v-model="reviewForm.note" type="textarea" :rows="4" maxlength="4000" show-word-limit /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" :disabled="!currentJobCanWrite" @click="saveReview">{{ $t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import api from '@/utils/api'
import {
  createExecutionFailureSuggestion,
  getExecutionFailureAnalysis,
  getExecutionFailureCases,
  saveExecutionFailureReview,
} from '@/api/executions.js'

const { t } = useI18n()
const route = useRoute()
let disposed = false
let loadSequence = 0
let loadedScope = null
let caseRequestSequence = 0
let reviewGeneration = 0
const jobId = ref(null)
const loadedJob = ref(null)
const analysis = ref(null)
const currentJobCanWrite = computed(() => Boolean(loadedScope?.()) && String(loadedJob.value?.id ?? '') === String(jobId.value ?? '') && loadedJob.value?.can_write === true)
const clusters = ref([])
const loading = ref(false)
const loadError = ref('')
const saving = ref(false)
const suggestingSignature = ref('')
const dialogVisible = ref(false)
const activeCluster = ref(null)
const activeCaseKey = ref('')
const caseCluster = ref(null)
const caseKeys = ref([])
const caseCount = ref(0)
const casePage = ref(1)
const casePageSize = ref(20)
const caseLoading = ref(false)
const caseLoadError = ref(false)
const reviewForm = ref({ category: 'UNKNOWN', note: '' })
const categories = ['PRODUCT', 'TEST', 'ENVIRONMENT', 'INFRASTRUCTURE', 'DATA', 'PERFORMANCE', 'TIMEOUT', 'UNKNOWN']

const message = (key, fallback, params) => {
  const translated = t(key, params)
  return translated === key ? fallback : translated
}
const percent = value => `${Math.round((Number(value) || 0) * 100)}%`
const nullablePercent = value => value === null || value === undefined ? '—' : percent(value)
const confidence = value => value === null || value === undefined ? '' : `${Math.round(Number(value) * 100)}%`
const aiUnavailableText = computed(() => analysis.value?.ai_unavailable_reason === 'disabled'
  ? message('execution.failureReview.aiDisabled', 'AI classification is disabled; deterministic rule classification is still available.')
  : message('execution.failureReview.aiNoModel', 'AI classification is unavailable because no authorized reviewer model is configured.'))

const resetJob = () => {
  loadSequence++
  caseRequestSequence++
  reviewGeneration++
  loadedScope = null
  loadedJob.value = null
  analysis.value = null
  clusters.value = []
  loading.value = false
  saving.value = false
  suggestingSignature.value = ''
  dialogVisible.value = false
  activeCluster.value = null
  activeCaseKey.value = ''
  caseCluster.value = null
  caseKeys.value = []
  caseCount.value = 0
  casePage.value = 1
  caseLoading.value = false
  caseLoadError.value = false
  loadError.value = ''
}

const load = async () => {
  if (disposed) return
  const id = Number(jobId.value)
  if (!Number.isSafeInteger(id) || id <= 0) {
    resetJob()
    loadError.value = message('execution.failureReview.invalidJob', 'Enter a valid Job ID.')
    return
  }
  const sequence = ++loadSequence
  caseRequestSequence++
  caseCluster.value = null
  caseKeys.value = []
  caseCount.value = 0
  casePage.value = 1
  caseLoading.value = false
  caseLoadError.value = false
  const isCurrent = () => !disposed && sequence === loadSequence && Number(jobId.value) === id
  loadedScope = null
  loading.value = true
  loadError.value = ''
  analysis.value = null
  clusters.value = []
  loadedJob.value = null
  try {
    const [jobResponse, analysisResponse] = await Promise.all([
      api.get(`/executions/jobs/${id}/`),
      getExecutionFailureAnalysis(id),
    ])
    if (!isCurrent()) return
    if (Number(jobResponse.data?.id) !== id || Number(analysisResponse.data?.job_id) !== id) throw new Error('Invalid job response')
    loadedScope = isCurrent
    loadedJob.value = jobResponse.data
    analysis.value = analysisResponse.data
    clusters.value = Array.isArray(analysisResponse.data?.clusters) ? analysisResponse.data.clusters : []
  } catch (error) {
    if (!isCurrent()) return
    loadError.value = error.response?.data?.detail || message('execution.failureReview.loadFailed', 'Unable to load failure analysis for this job.')
    ElMessage.error(loadError.value)
  } finally {
    if (isCurrent()) loading.value = false
  }
}

watch(dialogVisible, visible => {
  if (!visible) {
    reviewGeneration += 1
    saving.value = false
  }
}, { flush: 'sync' })

watch(jobId, resetJob, { flush: 'sync' })
watch(() => route.query.job, value => {
  const raw = Array.isArray(value) ? value[0] : value
  const id = Number(raw)
  if (raw === undefined || raw === null || raw === '' || !Number.isSafeInteger(id) || id <= 0) {
    jobId.value = null
    resetJob()
    return
  }
  jobId.value = id
  load()
}, { immediate: true })

const handleExpandChange = (row, expandedRows) => {
  const expanded = Array.isArray(expandedRows) && expandedRows.some(item => item.signature === row.signature)
  if (expanded) return loadFailureCases(row, 1)
  if (caseCluster.value?.signature === row.signature) {
    caseRequestSequence++
    caseCluster.value = null
    caseKeys.value = []
    caseCount.value = 0
    caseLoading.value = false
    caseLoadError.value = false
  }
}

const loadFailureCases = async (row, page = 1) => {
  const id = Number(jobId.value)
  const signature = row?.signature
  const scope = loadedScope
  if (!Number.isSafeInteger(id) || id <= 0 || !signature || !scope?.()) return
  const request = ++caseRequestSequence
  const isCurrent = () => !disposed
    && request === caseRequestSequence
    && scope === loadedScope
    && scope()
    && Number(jobId.value) === id
    && Number(analysis.value?.job_id) === id
    && caseCluster.value?.signature === signature
    && casePage.value === page
  caseCluster.value = { ...row }
  casePage.value = page
  caseKeys.value = []
  caseCount.value = 0
  caseLoadError.value = false
  caseLoading.value = true
  try {
    const { data } = await getExecutionFailureCases(id, { signature, page, page_size: casePageSize.value })
    if (!isCurrent()) return
    caseKeys.value = Array.isArray(data?.results) ? data.results.filter(item => typeof item === 'string') : []
    caseCount.value = Number(data?.count ?? caseKeys.value.length)
  } catch (error) {
    if (isCurrent()) caseLoadError.value = true
  } finally {
    if (isCurrent()) caseLoading.value = false
  }
}

const requestSuggestion = async row => {
  if (!currentJobCanWrite.value || !analysis.value?.ai_available || row.ai_suggestion || suggestingSignature.value) return
  const id = Number(jobId.value)
  const isCurrent = loadedScope
  suggestingSignature.value = row.signature
  try {
    await createExecutionFailureSuggestion(id, row.signature)
    if (!isCurrent?.()) return
    ElMessage.success(message('execution.failureReview.suggestionSaved', 'AI suggestion recorded for human review.'))
    suggestingSignature.value = ''
    await load()
  } catch (error) {
    if (isCurrent?.()) ElMessage.error(error.response?.data?.detail || message('execution.failureReview.suggestionFailed', 'Unable to create an AI suggestion.'))
  } finally {
    if (isCurrent?.()) suggestingSignature.value = ''
  }
}

const openReview = row => {
  if (!currentJobCanWrite.value) return
  reviewGeneration += 1
  activeCluster.value = { ...row }
  activeCaseKey.value = ''
  reviewForm.value = {
    category: row.ai_suggestion?.category || row.category || 'UNKNOWN',
    note: '',
  }
  dialogVisible.value = true
}

const openCaseReview = (row, caseKey) => {
  if (!currentJobCanWrite.value || caseCluster.value?.signature !== row?.signature
    || !caseKeys.value.includes(caseKey)) return
  openReview(row)
  activeCaseKey.value = caseKey
}

const saveReview = async () => {
  const scope = loadedScope
  const generation = reviewGeneration
  const id = Number(jobId.value)
  const cluster = activeCluster.value && { ...activeCluster.value }
  const caseKey = activeCaseKey.value
  const isCurrent = () => scope === loadedScope
    && Boolean(scope?.())
    && generation === reviewGeneration
    && dialogVisible.value
    && String(activeCluster.value?.signature) === String(cluster?.signature)
    && activeCaseKey.value === caseKey
  if (!currentJobCanWrite.value || !cluster || !isCurrent() || saving.value) return
  const payload = {
    signature: cluster.signature,
    ...(caseKey ? { case_key: caseKey } : {}),
    category: reviewForm.value.category,
    note: reviewForm.value.note,
  }
  saving.value = true
  try {
    await saveExecutionFailureReview(id, payload)
    if (!isCurrent()) return
    dialogVisible.value = false
    ElMessage.success(message('execution.failureReview.saved', 'Feedback saved.'))
    saving.value = false
    await load()
  } catch (error) {
    if (isCurrent()) ElMessage.error(error.response?.data?.detail || message('execution.failureReview.saveFailed', 'Unable to save feedback.'))
  } finally {
    if (scope === loadedScope && generation === reviewGeneration) saving.value = false
  }
}

onBeforeUnmount(() => { disposed = true; resetJob() })
</script>

<style scoped>
.failure-review { padding: 24px; }
.review-message { margin-bottom: 16px; }
.page-header { display: flex; justify-content: space-between; margin-bottom: 18px; }
.page-header h1 { margin: 0; font-size: 24px; }
.page-header p { color: var(--el-text-color-secondary); }
.metrics-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
.metrics-grid .el-card :deep(.el-card__body) { display: grid; gap: 6px; }
.metrics-grid span, .metrics-grid small { color: var(--el-text-color-secondary); }
.metrics-grid strong { font-size: 24px; }
.suggestion-cell { display: grid; gap: 4px; }
.suggestion-cell small { overflow: hidden; color: var(--el-text-color-secondary); text-overflow: ellipsis; white-space: nowrap; }
.evidence-details { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 8px 20px; }
.evidence-details .digest { flex-basis: 100%; color: var(--el-text-color-secondary); font-family: monospace; }
.evidence-note { margin: 12px 0 0; color: var(--el-text-color-secondary); }
.dialog-evidence { display: grid; gap: 8px; margin-bottom: 20px; overflow-wrap: anywhere; }
@media (max-width: 900px) { .metrics-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 560px) { .metrics-grid { grid-template-columns: 1fr; } }
</style>
