<template>
  <div class="execution-task-center">
    <div class="page-header">
      <div>
        <h1>{{ $t('execution.taskCenter.title') }}</h1>
        <p class="page-subtitle">{{ $t('execution.taskCenter.subtitle') }}</p>
      </div>
      <div class="header-actions">
        <el-button type="primary" :icon="Plus" @click="openRunDialog">{{ thisMessage('execution.taskCenter.newRun', null, 'New run') }}</el-button>
        <el-button @click="router.push({ name: 'ExecutionFailureReview' })">{{ $t('execution.failureReview.nav') }}</el-button>
        <el-button type="primary" plain @click="router.push({ name: 'ExecutionQualityLoop' })">{{ $t('execution.qualityLoop.nav') }}</el-button>
        <el-button @click="router.push({ name: 'ExecutionEvidenceExplorer' })">{{ $t('menu.evidenceExplorer') }}</el-button>
        <el-button @click="router.push({ name: 'ExecutionSourceBindings' })">{{ $t('menu.sourceBindings') }}</el-button>
        <el-button :icon="Refresh" :loading="loading" @click="loadJobs">{{ $t('common.refresh') }}</el-button>
      </div>
    </div>

    <el-card shadow="never" class="filter-card">
      <el-form :inline="true" @submit.prevent="applyFilters">
        <el-form-item :label="$t('execution.taskCenter.search')">
          <el-input v-model="filters.search" clearable :placeholder="$t('execution.taskCenter.searchPlaceholder')" @keyup.enter="applyFilters" />
        </el-form-item>
        <el-form-item :label="$t('execution.taskCenter.status')">
          <el-select v-model="filters.status" clearable :placeholder="$t('execution.taskCenter.allStatuses')">
            <el-option v-for="item in statusOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.taskCenter.source')">
          <el-select v-model="filters.source_type" clearable :placeholder="$t('execution.taskCenter.allSources')">
            <el-option v-for="item in sourceOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :icon="Search" @click="applyFilters">{{ $t('common.search') }}</el-button>
          <el-button @click="resetFilters">{{ $t('common.reset') }}</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card shadow="never" class="table-card">
      <el-table :data="jobs" v-loading="loading" row-key="id" @row-click="openTimeline">
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column :label="$t('execution.taskCenter.source')" min-width="150">
          <template #default="scope">
            <el-tag size="small" effect="plain">{{ sourceLabel(scope.row.source_type) }}</el-tag>
            <span class="source-id">{{ scope.row.source_id || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('execution.taskCenter.executorStatus')" width="140">
          <template #default="scope"><el-tag size="small" :type="statusType(scope.row.executor_status)">{{ scope.row.executor_status || '-' }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="build_reference" :label="$t('execution.taskCenter.build')" min-width="150" show-overflow-tooltip />
        <el-table-column :label="$t('execution.taskCenter.status')" width="150">
          <template #default="scope"><el-tag :type="statusType(scope.row.status)">{{ statusLabel(scope.row.status) }}</el-tag></template>
        </el-table-column>
        <el-table-column :label="$t('execution.taskCenter.qualityGate')" width="120">
          <template #default="scope">
            <el-tag v-if="scope.row.quality_gate_result?.configured" size="small" :type="scope.row.quality_gate_result.passed ? 'success' : 'danger'">
              {{ scope.row.quality_gate_result.passed ? $t('execution.taskCenter.gatePassed') : $t('execution.taskCenter.gateFailed') }}
            </el-tag>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column prop="attempt" :label="$t('execution.taskCenter.attempts')" width="95" />
        <el-table-column prop="priority" :label="$t('execution.taskCenter.priority')" width="100" />
        <el-table-column prop="created_at" :label="$t('execution.taskCenter.createdAt')" width="180">
          <template #default="scope">{{ formatDate(scope.row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="$t('execution.taskCenter.actions')" width="390" fixed="right">
          <template #default="scope">
            <el-button link type="primary" @click.stop="openTimeline(scope.row)">{{ $t('execution.taskCenter.view') }}</el-button>
            <el-button v-if="canCancel(scope.row)" link type="warning" @click.stop="cancelJob(scope.row)">{{ $t('execution.taskCenter.cancel') }}</el-button>
            <el-tooltip v-if="canRetryStatus(scope.row)" :content="retryBlockedReason(scope.row)" :disabled="canRetry(scope.row)">
              <span>
                <el-button link type="success" :disabled="!canRetry(scope.row)" @click.stop="retryJob(scope.row)">
                  {{ canRetry(scope.row) ? $t('execution.taskCenter.retry') : thisMessage('execution.taskCenter.retryUnavailable', null, 'Retry unavailable') }}
                </el-button>
              </span>
            </el-tooltip>
            <el-button v-if="canReviewFailures(scope.row)" link type="primary" @click.stop="openFailureReview(scope.row)">
              {{ thisMessage('execution.taskCenter.reviewFailures', null, 'Review failures') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && jobs.length === 0" :description="$t('execution.taskCenter.empty')" />
      <div class="pagination">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next, jumper"
          @size-change="loadJobs"
          @current-change="loadJobs"
        />
      </div>
    </el-card>

    <el-dialog v-model="runDialogVisible" :title="thisMessage('execution.taskCenter.newRun', null, 'New run')" width="650px" destroy-on-close>
      <el-form label-width="170px">
        <el-form-item :label="thisMessage('execution.taskCenter.project', null, 'Project')" required>
          <el-select v-model="runForm.project" clearable filterable :loading="projectsLoading" :disabled="runSubmitting" :placeholder="thisMessage('execution.taskCenter.selectProject', null, 'Select a project')" @change="changeRunProject">
            <el-option v-for="item in writableRunProjects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="thisMessage('execution.taskCenter.sourceType', null, 'Source type')" required>
          <el-select v-model="runForm.source_type" :disabled="runSubmitting" @change="changeRunSourceType">
            <el-option v-for="item in runnableSourceOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="thisMessage('execution.taskCenter.sourceBinding', null, 'Source binding')" required>
          <el-select v-model="runForm.binding_id" clearable filterable :loading="bindingsLoading" :disabled="!runForm.project || runSubmitting" :placeholder="thisMessage('execution.taskCenter.selectBinding', null, 'Select a source binding')" @change="selectRunBinding">
            <el-option v-for="item in runBindings" :key="item.id" :label="bindingLabel(item)" :value="item.id" />
          </el-select>
          <el-button v-if="runForm.project && runBindings.length === 0 && !bindingsLoading" class="binding-link" link type="primary" @click="router.push({ name: 'ExecutionSourceBindings' })">
            {{ thisMessage('execution.taskCenter.createBinding', null, 'Create a source binding') }}
          </el-button>
        </el-form-item>
        <el-descriptions v-if="selectedBinding && selectedSource" :column="1" border class="run-source-details">
          <el-descriptions-item :label="thisMessage('execution.taskCenter.sourceName', null, 'Native source')">{{ selectedSource.label }}</el-descriptions-item>
          <el-descriptions-item v-if="selectedBinding.source_type === 'api'" :label="thisMessage('execution.taskCenter.nativeEnvironment', null, 'Native environment (authoritative)')">
            {{ selectedSource.environment?.name || (selectedSource.catalog_truncated ? thisMessage('execution.taskCenter.nativeEnvironmentUnresolved', null, 'Native environment could not be resolved from the truncated catalog') : thisMessage('execution.taskCenter.noNativeEnvironment', null, 'No native environment configured')) }}
          </el-descriptions-item>
          <el-descriptions-item :label="thisMessage('execution.taskCenter.routeReadiness', null, 'Dispatch readiness')">
            <el-tag :type="bindingReadiness === 'ready' ? 'success' : 'warning'">{{ readinessLabel(bindingReadiness) }}</el-tag>
          </el-descriptions-item>
        </el-descriptions>
        <el-alert
          v-if="selectedBinding && bindingReadiness !== 'ready'"
          class="run-readiness-alert"
          type="warning"
          :closable="false"
          :title="readinessLabel(bindingReadiness)"
          :description="thisMessage('execution.taskCenter.notReadyHint', null, 'Dispatch readiness is shown below. Unsupported routes will return an explicit unsupported result.')"
        />
        <el-alert
          v-if="ignoredApiEnvironmentMetadata"
          class="run-readiness-alert"
          type="info"
          :closable="false"
          :title="thisMessage('execution.taskCenter.ignoredEnvironmentMetadata', { value: ignoredApiEnvironmentMetadata }, 'Binding metadata environment {value} is informational only; the native suite environment is authoritative.')"
        />
        <el-alert
          v-if="selectedBinding && selectedSource?.catalog_truncated"
          class="run-readiness-alert"
          type="info"
          :closable="false"
          :title="thisMessage('execution.taskCenter.catalogLookupRequired', null, 'Native catalog listing is truncated.')"
          :description="thisMessage('execution.taskCenter.catalogLookupHint', null, 'This binding is already backend-validated and can be dispatched, but the native environment could not be resolved from the first 500 catalog entries.')"
        />
        <el-alert
          v-if="runSubmissionError"
          class="run-readiness-alert"
          type="warning"
          :closable="false"
          :title="thisMessage('execution.taskCenter.retryAvailable', null, 'Submission is safe to retry')"
          :description="runSubmissionError"
        />
      </el-form>
      <template #footer>
        <el-button @click="runDialogVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="runSubmitting" :disabled="!canSubmitRun" @click="submitExecution">
          {{ bindingReadiness === 'ready' ? thisMessage('execution.taskCenter.submitRun', null, 'Create and dispatch') : thisMessage('execution.taskCenter.submitUnsupported', null, 'Submit for readiness result') }}
        </el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="timelineVisible" :title="$t('execution.taskCenter.detail')" size="720px" @closed="closeTimeline">
      <el-skeleton v-if="timelineLoading" :rows="8" animated />
      <template v-else-if="timeline">
        <el-descriptions :column="2" border class="timeline-summary">
          <el-descriptions-item label="ID">{{ timeline.job.id }}</el-descriptions-item>
          <el-descriptions-item :label="$t('execution.taskCenter.source')">{{ sourceLabel(timeline.job.source_type) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('execution.taskCenter.finalStatus')">{{ statusLabel(timeline.job.final_status || timeline.job.status) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('execution.taskCenter.executorStatus')">{{ timeline.job.executor_status || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('execution.taskCenter.bindingStatus')">{{ timeline.job.source_binding_status || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('execution.taskCenter.policyVersion')">{{ timeline.job.quality_gate_result?.policy_version || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('execution.taskCenter.qualityGate')">
            <el-tag v-if="timeline.job.quality_gate_result?.configured" size="small" :type="timeline.job.quality_gate_result.passed ? 'success' : 'danger'">
              {{ timeline.job.quality_gate_result.passed ? $t('execution.taskCenter.gatePassed') : $t('execution.taskCenter.gateFailed') }}
            </el-tag>
            <span v-else>-</span>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('execution.taskCenter.finalResult')">{{ JSON.stringify(timeline.job.final_result || {}) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('execution.taskCenter.error')">{{ timeline.job.error_message || '-' }}</el-descriptions-item>
        </el-descriptions>
        <el-tabs v-model="activeTab" class="timeline-tabs">
          <el-tab-pane :label="$t('execution.taskCenter.attempts')" name="attempts">
            <el-table :data="timeline.attempts" size="small">
              <el-table-column prop="attempt_number" label="#" width="60" />
              <el-table-column prop="status" :label="$t('execution.taskCenter.status')">
                <template #default="scope"><el-tag size="small" :type="statusType(scope.row.status)">{{ statusLabel(scope.row.status) }}</el-tag></template>
              </el-table-column>
              <el-table-column prop="worker" :label="$t('execution.taskCenter.worker')" />
              <el-table-column prop="error_message" :label="$t('execution.taskCenter.error')" show-overflow-tooltip />
              <el-table-column prop="retry_reason" :label="$t('execution.taskCenter.retryReason')" show-overflow-tooltip />
              <el-table-column prop="is_final" :label="$t('execution.taskCenter.finalAttempt')" width="110">
                <template #default="scope"><el-tag v-if="scope.row.is_final" size="small" type="success">{{ $t('execution.taskCenter.yes') }}</el-tag><span v-else>-</span></template>
              </el-table-column>
            </el-table>
          </el-tab-pane>
          <el-tab-pane :label="$t('execution.taskCenter.steps')" name="steps">
            <el-table :data="timeline.steps" size="small">
              <el-table-column prop="case_key" label="Case" min-width="140" />
              <el-table-column prop="step_key" label="Step" min-width="140" />
              <el-table-column prop="status" :label="$t('execution.taskCenter.status')">
                <template #default="scope"><el-tag size="small" :type="statusType(scope.row.status)">{{ statusLabel(scope.row.status) }}</el-tag></template>
              </el-table-column>
              <el-table-column prop="duration_ms" label="ms" width="80" />
            </el-table>
          </el-tab-pane>
          <el-tab-pane :label="$t('execution.taskCenter.artifacts')" name="artifacts">
            <el-table :data="timeline.artifacts" size="small">
              <el-table-column prop="media_type" :label="$t('execution.taskCenter.type')" width="150" />
              <el-table-column :label="$t('execution.taskCenter.uri')" min-width="260">
                <template #default="scope">
                  <div class="artifact-reference">
                    <el-link v-if="safeArtifactHref(scope.row.uri)" :href="safeArtifactHref(scope.row.uri)" target="_blank" rel="noopener noreferrer" :title="scope.row.uri">{{ scope.row.uri }}</el-link>
                    <span v-else :title="artifactFallback(scope.row)">{{ scope.row.uri }}</span>
                    <el-tooltip :content="$t('execution.evidence.copyReference')">
                      <el-button link :icon="DocumentCopy" :aria-label="$t('execution.evidence.copyReference')" @click.stop="copyReference(scope.row.uri)" />
                    </el-tooltip>
                  </div>
                </template>
              </el-table-column>
              <el-table-column prop="retention_policy" :label="$t('execution.taskCenter.retention')" width="110" />
            </el-table>
          </el-tab-pane>
          <el-tab-pane :label="$t('execution.taskCenter.aiSuggestions')" name="ai">
            <el-table :data="timeline.ai_suggestions || []" size="small">
              <el-table-column prop="kind" :label="$t('execution.taskCenter.kind')" min-width="150" />
              <el-table-column prop="model_name" :label="$t('execution.taskCenter.model')" min-width="140" />
              <el-table-column prop="status" :label="$t('execution.taskCenter.aiStatus')" width="110" />
              <el-table-column prop="suggestion_hash" :label="$t('execution.taskCenter.hash')" show-overflow-tooltip />
            </el-table>
            <el-empty v-if="!(timeline.ai_suggestions || []).length" :description="$t('execution.taskCenter.noAiSuggestions')" />
          </el-tab-pane>
        </el-tabs>
      </template>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useUserStore } from '@/stores/user'
import { ElMessage, ElMessageBox } from 'element-plus'
import { DocumentCopy, Plus, Refresh, Search } from '@element-plus/icons-vue'
import {
  cancelExecutionJob,
  createExecutionJob,
  dispatchExecutionJob,
  getExecutionJobTimeline,
  listExecutionJobs,
  listExecutionProjects,
  listExecutionSourceBindings,
  getExecutionSourceCatalogItem,
  retryExecutionJob,
} from '@/api/executions'
import {
  clearExecutionRequest,
  copyArtifactReference,
  createOrResumeExecutionRequest,
  executionRequestFingerprint,
  newExecutionIdempotencyKey,
  safeArtifactHref,
  saveExecutionJobId,
  shouldPollExecutionTimeline,
} from '@/utils/execution-workflows.mjs'

const router = useRouter()
const userStore = useUserStore()
const { t } = useI18n()
const jobs = ref([])
const loading = ref(false)
const timeline = ref(null)
const timelineVisible = ref(false)
const timelineLoading = ref(false)
const selectedTimelineJobId = ref(null)
const activeTab = ref('attempts')
const pollTimer = ref(null)
const pollInProgress = ref(false)
const runSubmissionError = ref('')
let componentDisposed = false
let timelineRequestSequence = 0
let timelineController = null
let runBindingsRequestSequence = 0
let runSourceRequestSequence = 0
let runSubmissionSequence = 0
let jobsRequestSequence = 0
const captureSession = () => {
  const actorId = userStore.user?.id
  const generation = userStore.getSessionGeneration()
  return () => !componentDisposed && actorId != null &&
    actorId === userStore.user?.id && generation === userStore.getSessionGeneration()
}
const pagination = ref({ page: 1, pageSize: 20, total: 0 })
const filters = ref({ search: '', status: '', source_type: '' })
const runDialogVisible = ref(false)
const runSubmitting = ref(false)
const projectsLoading = ref(false)
const bindingsLoading = ref(false)
const runProjects = ref([])
const runBindings = ref([])
const selectedSource = ref(null)
const runCatalogTruncated = ref(false)
const runForm = ref({ project: null, source_type: 'api', binding_id: null })

const statusOptions = [
  { value: 'pending', label: 'Pending' }, { value: 'queued', label: 'Queued' },
  { value: 'running', label: 'Running' }, { value: 'cancel_requested', label: 'Cancel requested' },
  { value: 'cancelled', label: 'Cancelled' }, { value: 'passed', label: 'Passed' },
  { value: 'succeeded', label: 'Succeeded' }, { value: 'completed', label: 'Completed' },
  { value: 'failed', label: 'Failed' }, { value: 'blocked', label: 'Blocked' },
  { value: 'unsupported', label: 'Unsupported' },
]
const sourceOptions = [
  { value: 'api', label: 'API' }, { value: 'ui', label: 'UI' }, { value: 'app', label: 'APP' },
  { value: 'performance', label: 'Performance' }, { value: 'ci', label: 'CI' }, { value: 'manual', label: 'Manual' },
]
const runnableSourceOptions = sourceOptions.filter(item => ['api', 'ui', 'app', 'performance'].includes(item.value))
const sourceLabels = Object.fromEntries(sourceOptions.map(item => [item.value, item.label]))
const terminalStatuses = new Set(['cancelled', 'passed', 'succeeded', 'completed', 'failed', 'blocked', 'unsupported'])
const writableRunProjects = computed(() => runProjects.value.filter(item => item.can_write === true))
const selectedRunProject = computed(() => writableRunProjects.value.find(item => String(item.id) === String(runForm.value.project)) || null)
const selectedBinding = computed(() => runBindings.value.find(item => item.id === runForm.value.binding_id) || null)
const bindingReadiness = computed(() => {
  if (!selectedBinding.value) return 'missing'
  if (!selectedSource.value) return runCatalogTruncated.value ? 'catalog_truncated' : 'invalid'
  if (!selectedBinding.value.route_configured) return 'unsupported'
  if (selectedBinding.value.source_type === 'app' && selectedBinding.value.metadata?.approved !== true) return 'approval_required'
  return 'ready'
})
const canSubmitRun = computed(() => Boolean(
  selectedRunProject.value && selectedBinding.value?.can_write === true && selectedSource.value &&
  !runSubmitting.value && bindingReadiness.value !== 'approval_required'
))
const ignoredApiEnvironmentMetadata = computed(() => {
  const value = selectedBinding.value?.source_type === 'api' ? selectedBinding.value?.metadata?.environment : null
  return value ? String(value) : ''
})

const loadJobs = async () => {
  const sessionIsCurrent = captureSession()
  const sequence = ++jobsRequestSequence
  loading.value = true
  try {
    const response = await listExecutionJobs({
      page: pagination.value.page,
      page_size: pagination.value.pageSize,
      search: filters.value.search || undefined,
      status: filters.value.status || undefined,
      source_type: filters.value.source_type || undefined,
      ordering: '-created_at',
    })
    if (!sessionIsCurrent() || sequence !== jobsRequestSequence) return
    const data = response.data || {}
    jobs.value = data.results || (Array.isArray(data) ? data : [])
    pagination.value.total = data.count ?? jobs.value.length
  } catch (error) {
    if (sessionIsCurrent() && sequence === jobsRequestSequence) ElMessage.error(error.response?.data?.detail || 'Failed to load execution jobs')
  } finally {
    if (sessionIsCurrent() && sequence === jobsRequestSequence) {
      loading.value = false
      refreshPolling()
    }
  }
}

const applyFilters = () => { pagination.value.page = 1; loadJobs() }
const resetFilters = () => { filters.value = { search: '', status: '', source_type: '' }; applyFilters() }

const loadTimeline = async (jobId, { initial = false } = {}) => {
  const sessionIsCurrent = captureSession()
  if (!initial && timelineLoading.value) return
  timelineController?.abort()
  const controller = new AbortController()
  timelineController = controller
  const sequence = ++timelineRequestSequence
  selectedTimelineJobId.value = jobId
  timelineLoading.value = initial
  try {
    const response = await getExecutionJobTimeline(jobId, { signal: controller.signal })
    if (sessionIsCurrent() && sequence === timelineRequestSequence && selectedTimelineJobId.value === jobId) timeline.value = response.data
  } catch (error) {
    if (sessionIsCurrent() && !controller.signal.aborted && sequence === timelineRequestSequence) {
      ElMessage.error(error.response?.data?.detail || 'Failed to load execution details')
    }
  } finally {
    if (sessionIsCurrent() && sequence === timelineRequestSequence) {
      timelineLoading.value = false
      refreshPolling()
    }
  }
}

const openTimeline = async row => {
  selectedTimelineJobId.value = row.id
  timelineVisible.value = true
  timeline.value = null
  activeTab.value = 'attempts'
  await loadTimeline(row.id, { initial: true })
}

const closeTimeline = () => {
  timelineRequestSequence += 1
  timelineController?.abort()
  timelineController = null
  selectedTimelineJobId.value = null
  timeline.value = null
  timelineLoading.value = false
  refreshPolling()
}

const pollOnce = async () => {
  if (pollInProgress.value) return
  pollInProgress.value = true
  try {
    await loadJobs()
    const jobId = selectedTimelineJobId.value
    if (shouldPollExecutionTimeline(timelineVisible.value, jobId, timeline.value) && !timelineLoading.value) {
      await loadTimeline(jobId)
    }
  } finally {
    pollInProgress.value = false
    refreshPolling()
  }
}

const cancelJob = async row => {
  const sessionIsCurrent = captureSession()
  if (!sessionIsCurrent() || row?.can_write !== true) return
  try {
    await ElMessageBox.confirm('Cancel this execution job?', 'Confirm', { type: 'warning' })
    if (!sessionIsCurrent()) return
    await cancelExecutionJob(row.id, 'cancelled from task center')
    if (!sessionIsCurrent()) return
    ElMessage.success('Cancellation requested')
    await loadJobs()
    if (sessionIsCurrent() && timelineVisible.value && selectedTimelineJobId.value === row.id) await loadTimeline(row.id, { initial: true })
  } catch (error) {
    if (!sessionIsCurrent()) return
    if (error !== 'cancel' && !error.response?.data?.detail) ElMessage.error('Failed to cancel execution')
    else if (error.response?.data?.detail) ElMessage.error(error.response.data.detail)
  }
}

const retryJob = async row => {
  const sessionIsCurrent = captureSession()
  if (!sessionIsCurrent() || !canRetry(row)) return
  try {
    await retryExecutionJob(row.id)
    if (!sessionIsCurrent()) return
    ElMessage.success('Retry queued')
    await loadJobs()
  } catch (error) {
    if (sessionIsCurrent()) ElMessage.error(error.response?.data?.detail || 'Failed to retry execution')
  }
}

const refreshPolling = () => {
  if (pollTimer.value) clearInterval(pollTimer.value)
  if (componentDisposed) return
  const pendingJobs = jobs.value.some(row => !terminalStatuses.has(row.status))
  const pendingTimeline = shouldPollExecutionTimeline(timelineVisible.value, selectedTimelineJobId.value, timeline.value)
  if (pendingJobs || pendingTimeline) pollTimer.value = setInterval(pollOnce, 5000)
}

const loadRunProjects = async () => {
  const sessionIsCurrent = captureSession()
  projectsLoading.value = true
  try {
    const pageSize = 100
    const response = await listExecutionProjects({ page_size: pageSize, page: 1 })
    if (!sessionIsCurrent()) return
    const data = response.data || {}
    if (Array.isArray(data)) {
      runProjects.value = data
      return
    }
    const results = data.results || []
    const pageCount = Math.ceil(Number(data.count ?? results.length) / pageSize)
    for (let page = 2; page <= pageCount; page += 1) {
      const next = await listExecutionProjects({ page_size: pageSize, page })
      if (!sessionIsCurrent()) return
      const nextData = next.data || {}
      if (Array.isArray(nextData)) break
      results.push(...(nextData.results || []))
    }
    runProjects.value = results
  } catch (error) {
    if (sessionIsCurrent()) ElMessage.error(error.response?.data?.detail || 'Failed to load accessible projects')
  } finally {
    if (sessionIsCurrent()) projectsLoading.value = false
  }
}

const loadRunBindings = async () => {
  const sessionIsCurrent = captureSession()
  const requestSequence = ++runBindingsRequestSequence
  runBindings.value = []
  selectedSource.value = null
  runCatalogTruncated.value = false
  if (!runForm.value.project) {
    bindingsLoading.value = false
    return
  }
  bindingsLoading.value = true
  try {
    const params = {
      project: runForm.value.project,
      source_type: runForm.value.source_type,
      enabled: true,
      page_size: 100,
      page: 1,
    }
    const response = await listExecutionSourceBindings(params)
    if (!sessionIsCurrent() || requestSequence !== runBindingsRequestSequence) return
    const data = response.data || {}
    const results = data.results || (Array.isArray(data) ? data : [])
    const pageCount = Math.ceil(Number(data.count ?? results.length) / params.page_size)
    for (let page = 2; page <= pageCount; page += 1) {
      const next = await listExecutionSourceBindings({ ...params, page })
      if (!sessionIsCurrent() || requestSequence !== runBindingsRequestSequence) return
      results.push(...(next.data?.results || []))
    }
    runBindings.value = results
  } catch (error) {
    if (sessionIsCurrent() && requestSequence === runBindingsRequestSequence) ElMessage.error(error.response?.data?.detail || 'Failed to load enabled source bindings')
  } finally {
    if (sessionIsCurrent() && requestSequence === runBindingsRequestSequence) bindingsLoading.value = false
  }
}

const openRunDialog = async () => {
  if (runSubmitting.value) return
  runForm.value = { project: null, source_type: 'api', binding_id: null }
  runBindings.value = []
  selectedSource.value = null
  runCatalogTruncated.value = false
  runSubmissionError.value = ''
  runDialogVisible.value = true
  if (!runProjects.value.length) await loadRunProjects()
}

const changeRunProject = () => {
  runForm.value.binding_id = null
  selectedSource.value = null
  runCatalogTruncated.value = false
  return loadRunBindings()
}
const changeRunSourceType = () => {
  runForm.value.binding_id = null
  selectedSource.value = null
  runCatalogTruncated.value = false
  return loadRunBindings()
}
const selectRunBinding = async () => {
  const sessionIsCurrent = captureSession()
  const requestSequence = ++runSourceRequestSequence
  selectedSource.value = null
  runCatalogTruncated.value = false
  const binding = selectedBinding.value
  if (!binding) return
  try {
    const response = await getExecutionSourceCatalogItem({
      source_type: binding.source_type,
      source_project_id: binding.source_project_id,
      source_id: binding.source_id,
    })
    if (!sessionIsCurrent() || requestSequence !== runSourceRequestSequence || selectedBinding.value?.id !== binding.id) return
    const catalog = response.data || {}
    selectedSource.value = catalog.source?.id === binding.source_id
      ? catalog.source
      : (catalog.sources || []).find(item => item.id === binding.source_id) || null
    runCatalogTruncated.value = Boolean(catalog.has_more_sources && !selectedSource.value)
  } catch (error) {
    if (sessionIsCurrent() && requestSequence === runSourceRequestSequence) ElMessage.error(error.response?.data?.detail || 'Failed to verify the native source')
  }
}

const submitExecution = async () => {
  const binding = selectedBinding.value
  const actorId = userStore.user?.id
  if (!canSubmitRun.value || actorId == null || !binding || !selectedSource.value || !runForm.value.project) return
  const sessionIsCurrent = captureSession()
  const sequence = ++runSubmissionSequence
  const submissionIsCurrent = () => sessionIsCurrent() && sequence === runSubmissionSequence
  const project = runForm.value.project
  runSubmitting.value = true
  runSubmissionError.value = ''
  try {
    const fingerprint = executionRequestFingerprint({
      actorId,
      project,
      sourceType: binding.source_type,
      sourceId: binding.source_id,
    })
    const storage = {
      getItem: key => window.localStorage.getItem(`${key}:${encodeURIComponent(fingerprint)}`),
      setItem: (key, value) => window.localStorage.setItem(`${key}:${encodeURIComponent(fingerprint)}`, value),
      removeItem: key => window.localStorage.removeItem(`${key}:${encodeURIComponent(fingerprint)}`),
    }
    let operation = createOrResumeExecutionRequest(storage, fingerprint, newExecutionIdempotencyKey)
    let jobId = operation.jobId
    if (!jobId) {
      const created = await createExecutionJob({
        project,
        source_type: binding.source_type,
        source_id: binding.source_id,
        trigger: 'manual',
        priority: 'normal',
      }, { headers: { 'Idempotency-Key': operation.key } })
      if (!submissionIsCurrent()) return
      jobId = created.data?.id
      if (!jobId) throw new Error('Execution job response did not include an ID')
      operation = saveExecutionJobId(storage, operation, jobId)
    } else {
      const existing = await getExecutionJobTimeline(jobId)
      if (!submissionIsCurrent()) return
      const existingJob = existing.data?.job
      if (existingJob?.status && existingJob.status !== 'pending') {
        clearExecutionRequest(storage)
        runDialogVisible.value = false
        ElMessage.success(thisMessage(
          'execution.taskCenter.resumedResult',
          { status: statusLabel(existingJob.final_status || existingJob.status) },
          'This submission already reached {status}.'
        ))
        await loadJobs()
        if (!submissionIsCurrent()) return
        await openTimeline({ id: jobId })
        return
      }
    }

    let dispatchResult
    try {
      const dispatched = await dispatchExecutionJob(jobId)
      if (!submissionIsCurrent()) return
      dispatchResult = dispatched.data
    } catch (error) {
      if (!submissionIsCurrent()) return
      if (!error.response?.data?.receipt) throw error
      dispatchResult = error.response.data
    }
    const receipt = dispatchResult?.receipt
    if (!receipt) throw new Error('Dispatch response did not include a receipt')
    clearExecutionRequest(storage)
    if (receipt.status === 'unsupported' || receipt.supported === false) {
      ElMessage.warning(receipt.message || thisMessage('execution.taskCenter.unsupportedResult', null, 'This source has no configured execution route.'))
    } else if (receipt.status === 'failed') {
      ElMessage.error(receipt.message || thisMessage('execution.taskCenter.dispatchFailed', null, 'Execution dispatch failed.'))
    } else {
      ElMessage.success(thisMessage(
        'execution.taskCenter.submittedResult',
        { status: statusLabel(receipt.status) },
        'Execution accepted with status {status}.'
      ))
    }
    runDialogVisible.value = false
    await loadJobs()
    if (!submissionIsCurrent()) return
    await openTimeline({ id: jobId })
  } catch (error) {
    if (!submissionIsCurrent()) return
    runSubmissionError.value = error.response?.data?.detail || error.message || thisMessage(
      'execution.taskCenter.submitFailed',
      null,
      'Submission status could not be confirmed. Retry this same source to safely resume.'
    )
    ElMessage.error(runSubmissionError.value)
  } finally {
    if (sequence === runSubmissionSequence) runSubmitting.value = false
  }
}

watch(() => userStore.user?.id, () => {
  runSubmissionSequence += 1
  runBindingsRequestSequence += 1
  runSourceRequestSequence += 1
  jobsRequestSequence += 1
  runSubmitting.value = false
  runDialogVisible.value = false
  runSubmissionError.value = ''
  runForm.value = { project: null, source_type: 'api', binding_id: null }
  runProjects.value = []
  runBindings.value = []
  selectedSource.value = null
  runCatalogTruncated.value = false
  jobs.value = []
  pagination.value.page = 1
  pagination.value.total = 0
  loading.value = false
  projectsLoading.value = false
  bindingsLoading.value = false
  timelineVisible.value = false
  closeTimeline()
  if (userStore.user?.id != null && !componentDisposed) {
    loadJobs()
    loadRunProjects()
  }
}, { flush: 'sync' })

const sourceLabel = value => sourceLabels[value] || value || '-'
const statusLabel = value => statusOptions.find(item => item.value === value)?.label || value || '-'
const statusType = value => ({
  passed: 'success', succeeded: 'success', completed: 'success', failed: 'danger', blocked: 'danger',
  unsupported: 'warning', cancelled: 'info', cancel_requested: 'warning', running: 'warning', queued: 'warning', pending: 'info',
}[value] || 'info')
const canCancel = row => row?.can_write === true && !terminalStatuses.has(row.status)
const canRetryStatus = row => ['failed', 'blocked', 'cancelled', 'unsupported'].includes(row?.status)
const canRetry = row => row?.can_write === true
  && canRetryStatus(row)
  && row?.executor_status === 'ready'
  && row?.execution_supported === true
const retryBlockedReason = row => {
  if (row?.can_write !== true) return thisMessage('execution.taskCenter.retryRequiresWrite', null, 'Write access to this project is required to retry.')
  if (row?.executor_status !== 'ready' || row?.execution_supported !== true) {
    return thisMessage('execution.taskCenter.retryNotReady', { status: readinessLabel(row?.executor_status || 'unsupported') }, 'Retry is unavailable because the executor is not ready: {status}.')
  }
  return ''
}
const canReviewFailures = row => ['failed', 'blocked'].includes(row?.final_status || row?.status)
const openFailureReview = row => router.push({
  name: 'ExecutionFailureReview',
  query: { job: String(row.id) },
})
const formatDate = value => value ? new Date(value).toLocaleString() : '-'
const bindingLabel = binding => `${sourceLabel(binding.source_type)} · ${binding.source_id}`
const readinessLabel = value => ({
  ready: thisMessage('execution.taskCenter.ready', null, 'Ready'),
  unsupported: thisMessage('execution.taskCenter.unsupported', null, 'No route configured'),
  approval_required: thisMessage('execution.taskCenter.approvalRequired', null, 'APP approval required'),
  invalid: thisMessage('execution.taskCenter.invalidBinding', null, 'Source is not in the native catalog'),
  catalog_truncated: thisMessage('execution.taskCenter.catalogTruncated', null, 'Source catalog lookup required'),
  missing: thisMessage('execution.taskCenter.missingBinding', null, 'Select a source binding'),
}[value] || value)
const artifactFallback = row => {
  if (row.retention_until && new Date(row.retention_until).getTime() < Date.now()) return thisMessage('execution.evidence.expired')
  return thisMessage('execution.evidence.copyOnly')
}
const copyReference = async reference => {
  try {
    await copyArtifactReference(reference)
    ElMessage.success(thisMessage('execution.evidence.copied'))
  } catch {
    ElMessage.warning(thisMessage('execution.evidence.copyFailed'))
  }
}
const thisMessage = (key, values, fallback) => {
  const translated = t(key, values)
  if (translated !== key || !fallback) return translated
  return fallback.replace(/\{(\w+)\}/g, (_match, name) => String(values?.[name] ?? `{${name}}`))
}

onMounted(() => { loadJobs(); loadRunProjects() })
onBeforeUnmount(() => {
  componentDisposed = true
  if (pollTimer.value) clearInterval(pollTimer.value)
  timelineRequestSequence += 1
  timelineController?.abort()
})
</script>

<style scoped>
.execution-task-center { padding: 24px; }
.page-header { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 18px; }
.page-header h1 { margin: 0; font-size: 24px; color: var(--el-text-color-primary); }
.page-subtitle { margin: 8px 0 0; color: var(--el-text-color-secondary); }
.header-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.filter-card, .table-card { margin-bottom: 16px; }
.source-id { display: inline-block; margin-left: 8px; color: var(--el-text-color-secondary); overflow-wrap: anywhere; }
.pagination { display: flex; justify-content: flex-end; padding-top: 18px; }
.timeline-summary, .run-source-details { margin-bottom: 16px; }
.timeline-tabs { min-height: 280px; }
.binding-link { margin: 6px 0 0; }
.run-readiness-alert { margin: 0 0 16px 170px; max-width: calc(100% - 170px); }
.artifact-reference { display: flex; align-items: center; gap: 8px; min-width: 0; }
.artifact-reference > span, .artifact-reference :deep(.el-link) { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
@media (max-width: 760px) {
  .execution-task-center { padding: 16px; }
  .page-header { flex-direction: column; }
  .header-actions { justify-content: flex-start; }
  .run-readiness-alert { margin-left: 0; max-width: 100%; }
}
</style>
