<template>
  <div class="cluster-page">
    <div class="page-header">
      <div>
        <p class="eyebrow">{{ t('qualityIntelligence.clusters.eyebrow') }}</p>
        <h1>{{ t('qualityIntelligence.clusters.title') }}</h1>
        <p class="subtitle">{{ t('qualityIntelligence.clusters.subtitle') }}</p>
      </div>
      <el-button :icon="Refresh" :loading="loading" @click="load">{{ t('qualityIntelligence.actions.refresh') }}</el-button>
    </div>
    <el-card shadow="never" class="filter-card">
      <el-form :inline="true" @submit.prevent="resetAndLoad">
        <el-form-item :label="t('qualityIntelligence.table.source')">
          <el-select v-model="filters.source_type" clearable :placeholder="t('qualityIntelligence.filters.allSources')">
            <el-option v-for="source in sourceOptions" :key="source" :label="sourceLabel(source)" :value="source" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('qualityIntelligence.clusters.status')">
          <el-select v-model="filters.resolved" clearable :placeholder="t('qualityIntelligence.clusters.allStatuses')">
            <el-option :label="t('qualityIntelligence.clusters.open')" value="false" />
            <el-option :label="t('qualityIntelligence.clusters.resolved')" value="true" />
          </el-select>
        </el-form-item>
        <el-button type="primary" @click="resetAndLoad">{{ t('common.search') }}</el-button>
      </el-form>
    </el-card>
    <el-alert v-if="error" type="error" :title="error" show-icon :closable="false" class="state-alert">
      <el-button link :loading="loading" @click="load">{{ t('testcase.retry') }}</el-button>
    </el-alert>
    <el-alert v-if="projectOptionsError" type="warning" :title="projectOptionsError" show-icon :closable="false" class="state-alert">
      <el-button link @click="load">{{ t('testcase.retry') }}</el-button>
    </el-alert>
    <el-card shadow="never">
      <el-table :data="clusters" v-loading="loading" row-key="id">
        <el-table-column :label="t('qualityIntelligence.table.source')" width="110">
          <template #default="{ row }">{{ sourceLabel(row.source_type) }}</template>
        </el-table-column>
        <el-table-column prop="test_key" :label="t('qualityIntelligence.table.testKey')" min-width="160" show-overflow-tooltip />
        <el-table-column prop="taxonomy_code" :label="t('qualityIntelligence.table.taxonomy')" width="130" />
        <el-table-column prop="signature" :label="t('qualityIntelligence.table.signature')" min-width="160" show-overflow-tooltip />
        <el-table-column prop="occurrence_count" :label="t('qualityIntelligence.clusters.occurrences')" width="100" />
        <el-table-column :label="t('qualityIntelligence.clusters.projectId')" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">{{ row.mapped_project_name || projectName(effectiveProject(row)) || '-' }}</template>
        </el-table-column>
        <el-table-column prop="owner_name" :label="t('qualityIntelligence.clusters.owner')" min-width="120" show-overflow-tooltip />
        <el-table-column :label="t('qualityIntelligence.clusters.defect')" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.defect_title || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('qualityIntelligence.clusters.status')" width="110">
          <template #default="{ row }"><el-tag size="small" :type="row.resolved_at ? 'success' : 'danger'">{{ row.resolved_at ? t('qualityIntelligence.clusters.resolved') : t('qualityIntelligence.clusters.open') }}</el-tag></template>
        </el-table-column>
        <el-table-column :label="t('qualityIntelligence.table.actions')" width="190" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" @click="openHistory(row)">{{ t('qualityIntelligence.clusters.history') }}</el-button>
            <el-button v-if="canManageCluster(row)" text type="primary" @click="openAction(row)">{{ t('qualityIntelligence.clusters.manage') }}</el-button>
            <span v-else>{{ t('project.readOnly') }}</span>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && !error && !clusters.length" :description="t('qualityIntelligence.clusters.empty')" />
      <div class="pagination-row"><el-pagination v-model:current-page="page" v-model:page-size="pageSize" layout="total, prev, pager, next" :total="total" @current-change="load" /></div>
    </el-card>
    <el-dialog v-model="historyDialog" :title="historyCluster ? `${t('qualityIntelligence.clusters.history')} · ${historyCluster.test_key}` : t('qualityIntelligence.clusters.history')" width="980px" destroy-on-close>
      <el-alert v-if="historyError" type="error" :title="historyError" :closable="false" show-icon>
        <el-button link @click="loadClusterHistory">{{ t('testcase.retry') }}</el-button>
      </el-alert>
      <el-table v-if="historyDialog && !historyError" v-loading="historyLoading" :data="historyRows" row-key="failure.id" size="small">
        <el-table-column :label="t('qualityIntelligence.table.execution')" min-width="130">
          <template #default="{ row }"><router-link v-if="row.run" :to="{ name: 'QualityRunDetail', params: { id: row.run.id } }">#{{ row.run.id }}</router-link><span v-else>-</span></template>
        </el-table-column>
        <el-table-column :label="t('qualityIntelligence.table.createdAt')" min-width="165"><template #default="{ row }">{{ formatDate(row.failure.created_at) }}</template></el-table-column>
        <el-table-column :label="t('qualityIntelligence.table.taxonomy')" min-width="150"><template #default="{ row }">{{ taxonomyLabel(row.failure.taxonomy_code) }}<small v-if="row.failure.subtype"> · {{ row.failure.subtype }}</small></template></el-table-column>
        <el-table-column :label="t('qualityIntelligence.maintenance.reviewEvidence')" min-width="270">
          <template #default="{ row }">
            <div>{{ row.failure.reviewed_at ? t('qualityIntelligence.labels.reviewed') : t('qualityIntelligence.labels.unreviewed') }}<span v-if="row.failure.classifier === 'HUMAN'"> · {{ t('qualityIntelligence.labels.humanCorrection') }}</span></div>
            <div v-if="row.failure.review_note" class="history-note">{{ row.failure.review_note }}</div>
            <div v-for="audit in row.review_history" :key="audit.id" class="history-note">{{ taxonomyLabel(audit.previous_taxonomy) }} → {{ taxonomyLabel(audit.new_taxonomy) }}</div>
            <div v-if="row.review_history_truncated || row.evidence_truncated" class="history-note">{{ t('qualityIntelligence.maintenance.historyTruncated') }}</div>
            <div v-if="!row.evidence.length" class="history-note">{{ t('qualityIntelligence.maintenance.evidence.MISSING') }}</div>
            <div v-for="evidence in row.evidence" :key="evidence.id" class="history-evidence">
              <el-tag size="small" effect="plain">{{ evidence.evidence_type }} · {{ t(`qualityIntelligence.maintenance.evidence.${evidence.availability}`, evidence.availability) }}</el-tag>
              <span>{{ evidence.source_uri || evidence.snippet || t('qualityIntelligence.runDetail.noSnippet') }}</span>
            </div>
          </template>
        </el-table-column>
        <template #empty><el-empty :description="t('qualityIntelligence.maintenance.noClusterHistory')" /></template>
      </el-table>
      <div class="pagination-row"><el-pagination v-model:current-page="historyPage" v-model:page-size="historyPageSize" layout="total, prev, pager, next" :total="historyTotal" @current-change="loadClusterHistory" /></div>
    </el-dialog>

    <el-dialog v-model="dialogVisible" :title="t('qualityIntelligence.clusters.manage')" width="620px" destroy-on-close>
      <el-alert v-if="optionsError" type="error" :title="optionsError" :closable="false" show-icon>
        <el-button link :loading="optionsLoading" @click="loadActionOptions">{{ t('testcase.retry') }}</el-button>
      </el-alert>
      <el-alert v-if="!projectOptions.length" type="info" :title="t('qualityIntelligence.clusters.noWritableProjects')" :closable="false" />
      <el-alert v-else-if="mappingPending || !effectiveProject(selected)" type="info" :title="t('qualityIntelligence.clusters.mapFirstHint')" :closable="false" />
      <el-form v-if="selected" label-position="top" :disabled="saving || !canManageCluster(selected)">
        <el-form-item :label="t('qualityIntelligence.clusters.projectId')">
          <el-select v-model="actionForm.project_id" filterable clearable>
            <el-option v-for="project in projectOptions" :key="project.id" :value="project.id" :label="project.name" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('qualityIntelligence.clusters.ownerId')">
          <el-select v-model="actionForm.owner_id" filterable clearable :loading="optionsLoading" :disabled="mappingPending || !optionsReady">
            <el-option v-for="owner in ownerOptions" :key="owner.id" :value="owner.id" :label="owner.username" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('qualityIntelligence.clusters.defectId')">
          <el-select v-model="actionForm.defect_id" filterable remote clearable :remote-method="searchDefects" :loading="optionsLoading" :disabled="!scopeReady || !optionsReady">
            <el-option v-for="defect in defectOptions" :key="defect.id" :value="defect.id" :label="defect.code ? `${defect.code} · ${defect.title}` : defect.title" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="!selected.defect && !actionForm.defect_id" :label="t('qualityIntelligence.clusters.defectTitle')"><el-input v-model="actionForm.title" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">{{ t('qualityIntelligence.actions.cancel') }}</el-button>
        <el-button @click="mapProject" :loading="saving" :disabled="!actionForm.project_id || !mappingPending">{{ t('qualityIntelligence.clusters.mapProject') }}</el-button>
        <el-button @click="assignOwner" :loading="saving" :disabled="mappingPending || !optionsReady">{{ t('qualityIntelligence.clusters.assignOwner') }}</el-button>
        <el-button v-if="selected && !selected.defect && !actionForm.defect_id" type="primary" @click="createDefect" :loading="saving" :disabled="!scopeReady || !optionsReady">{{ t('qualityIntelligence.clusters.createDefect') }}</el-button>
        <el-button v-else type="primary" @click="linkDefect" :loading="saving" :disabled="!scopeReady || !optionsReady || !actionForm.defect_id">{{ t('qualityIntelligence.clusters.linkDefect') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { Refresh } from '@element-plus/icons-vue'
import api from '@/utils/api'
import {
  assignQualityFailureCluster, createQualityFailureDefect, getQualityFailureClusterHistory, getQualityFailureClusters,
  linkQualityFailureDefect, mapQualityFailureClusterProject,
} from '@/api/quality-intelligence'

const { t } = useI18n()
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const projectOptionsError = ref('')
const clusters = ref([])
const projects = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const dialogVisible = ref(false)
const historyDialog = ref(false)
const historyLoading = ref(false)
const historyError = ref('')
const historyRows = ref([])
const historyCluster = ref(null)
const historyPage = ref(1)
const historyPageSize = ref(20)
const historyTotal = ref(0)
const selected = ref(null)
const ownerOptions = ref([])
const defectOptions = ref([])
const optionsLoading = ref(false)
const optionsReady = ref(false)
const optionsError = ref('')
const filters = reactive({ source_type: '', resolved: '' })
const actionForm = reactive({ project_id: null, owner_id: null, defect_id: null, title: '' })
const sourceOptions = ['API', 'UI', 'APP', 'PERF', 'CI', 'EXECUTION']
const sourceLabel = source => t(`qualityIntelligence.source.${source}`, source)
const rowsFrom = payload => payload?.results || payload?.items || (Array.isArray(payload) ? payload : [])
let disposed = false
let listRequest = 0
let dialogGeneration = 0
let optionRequest = 0
let defectRequest = 0
let historyRequest = 0
const projectOptions = computed(() => projects.value.filter(project => project.can_write === true))
const effectiveProject = row => row?.mapped_project || (row?.project_type === 'PROJECT' ? Number(row.project_id) : null)
const projectName = id => projects.value.find(project => String(project.id) === String(id))?.name || ''
const mappingPending = computed(() => Number(actionForm.project_id || 0) !== Number(effectiveProject(selected.value) || 0))
const scopeReady = computed(() => Boolean(effectiveProject(selected.value)) && !mappingPending.value)
const canManageCluster = row => {
  if (!row) return false
  const writable = id => projectOptions.value.some(project => String(project.id) === String(id))
  const original = row.project_type === 'PROJECT' ? writable(row.project_id)
    : ['API', 'UI', 'APP', 'PERF'].includes(row.source_type) && row.project_type === row.source_type
  return original && (!row.mapped_project || writable(row.mapped_project))
}
watch(dialogVisible, visible => { if (!visible) { dialogGeneration += 1; saving.value = false } }, { flush: 'sync' })

const load = async () => {
  if (disposed) return
  const request = ++listRequest
  loading.value = true
  error.value = ''
  projectOptionsError.value = ''
  try {
    const [clusterResult, projectResult] = await Promise.allSettled([
      getQualityFailureClusters({ page: page.value, page_size: pageSize.value, ...filters }),
      api.get('/projects/all/'),
    ])
    if (disposed || request !== listRequest) return
    if (clusterResult.status === 'fulfilled') {
      clusters.value = rowsFrom(clusterResult.value.data)
      total.value = Number(clusterResult.value.data?.count ?? clusters.value.length)
    } else {
      error.value = clusterResult.reason?.response?.data?.detail || t('qualityIntelligence.errors.loadFailures')
    }
    if (projectResult.status === 'fulfilled') {
      projects.value = rowsFrom(projectResult.value.data)
      projectOptionsError.value = ''
    } else {
      projectOptionsError.value = t('qualityIntelligence.clusters.optionsFailed')
    }
  } catch (requestError) {
    if (!disposed && request === listRequest) error.value = requestError?.response?.data?.detail || t('qualityIntelligence.errors.loadFailures')
  } finally {
    if (!disposed && request === listRequest) loading.value = false
  }
}
const resetAndLoad = () => { page.value = 1; return load() }
const openHistory = row => {
  historyCluster.value = row
  historyTotal.value = 0
  historyPage.value = 1
  historyDialog.value = true
  return loadClusterHistory()
}
const loadClusterHistory = async () => {
  if (disposed || !historyCluster.value) return
  const request = ++historyRequest
  historyRows.value = []
  historyLoading.value = true
  historyError.value = ''
  try {
    const response = await getQualityFailureClusterHistory(historyCluster.value.id, { page: historyPage.value, page_size: historyPageSize.value })
    if (disposed || request !== historyRequest || !historyDialog.value) return
    historyRows.value = rowsFrom(response.data)
    historyTotal.value = Number(response.data?.count ?? historyRows.value.length)
  } catch (requestError) {
    if (!disposed && request === historyRequest) historyError.value = requestError?.response?.data?.detail || t('qualityIntelligence.errors.loadHistory')
  } finally {
    if (!disposed && request === historyRequest) historyLoading.value = false
  }
}
const formatDate = value => value ? new Date(value).toLocaleString() : '-'
const taxonomyLabel = taxonomy => taxonomy ? t(`qualityIntelligence.taxonomy.${taxonomy}`, taxonomy) : '-'
const searchDefects = async (search = '') => {
  const projectId = effectiveProject(selected.value)
  const generation = dialogGeneration
  const request = ++defectRequest
  if (!projectId) { defectOptions.value = []; return true }
  const retained = defectOptions.value.find(defect => String(defect.id) === String(actionForm.defect_id))
  try {
    const response = await api.get('/defects/defects/', { params: { project_id: projectId, search: search || undefined, page: 1, page_size: 20 } })
    if (disposed || generation !== dialogGeneration || request !== defectRequest) return false
    const rows = rowsFrom(response.data)
    if (retained && !rows.some(defect => defect.id === retained.id)) rows.unshift(retained)
    if (selected.value?.defect && selected.value.defect_title && !rows.some(defect => defect.id === selected.value.defect)) {
      rows.unshift({ id: selected.value.defect, title: selected.value.defect_title })
    }
    defectOptions.value = rows
    return true
  } catch (requestError) {
    if (!disposed && generation === dialogGeneration && request === defectRequest) optionsError.value = requestError?.response?.data?.detail || t('qualityIntelligence.clusters.optionsFailed')
    return false
  }
}
const loadActionOptions = async () => {
  if (disposed || !selected.value) return
  const generation = dialogGeneration
  const request = ++optionRequest
  const projectId = effectiveProject(selected.value)
  optionsLoading.value = true
  optionsReady.value = false
  optionsError.value = ''
  try {
    const [response, defectsReady] = await Promise.all([
      api.get(projectId ? `/projects/${projectId}/members/` : '/auth/me/'), searchDefects(),
    ])
    if (disposed || generation !== dialogGeneration || request !== optionRequest) return
    ownerOptions.value = projectId ? rowsFrom(response.data) : [response.data]
    if (!ownerOptions.value.some(owner => String(owner.id) === String(actionForm.owner_id))) actionForm.owner_id = null
    optionsReady.value = defectsReady
  } catch (requestError) {
    if (!disposed && generation === dialogGeneration && request === optionRequest) optionsError.value = requestError?.response?.data?.detail || t('qualityIntelligence.clusters.optionsFailed')
  } finally {
    if (!disposed && generation === dialogGeneration && request === optionRequest) optionsLoading.value = false
  }
}
const openAction = async row => {
  if (!canManageCluster(row)) return
  dialogGeneration += 1
  saving.value = false
  selected.value = { ...row }
  Object.assign(actionForm, { project_id: effectiveProject(row), owner_id: row.owner || null, defect_id: row.defect || null, title: `Automated failure: ${row.signature || row.test_key || row.id}` })
  ownerOptions.value = []
  defectOptions.value = []
  dialogVisible.value = true
  await loadActionOptions()
}
const performAction = async (action, data, message = 'qualityIntelligence.clusters.saved') => {
  if (disposed || saving.value || !dialogVisible.value || !canManageCluster(selected.value)) return false
  const generation = dialogGeneration
  const id = selected.value.id
  const isCurrent = () => !disposed && generation === dialogGeneration && selected.value?.id === id && dialogVisible.value
  saving.value = true
  try {
    const response = await action(id, data)
    if (!isCurrent()) return false
    selected.value = { ...selected.value, ...response.data }
    Object.assign(actionForm, { project_id: effectiveProject(selected.value), owner_id: selected.value.owner || null, defect_id: selected.value.defect || null })
    await loadActionOptions()
    if (!isCurrent()) return false
    ElMessage.success(t(message))
    await load()
    return true
  } catch (requestError) {
    if (isCurrent()) ElMessage.error(requestError?.response?.data?.detail || t('qualityIntelligence.errors.review'))
    return false
  } finally {
    if (isCurrent()) saving.value = false
  }
}
const mapProject = () => {
  if (!mappingPending.value || !projectOptions.value.some(project => project.id === actionForm.project_id)) return false
  return performAction(mapQualityFailureClusterProject, { project_id: actionForm.project_id })
}
const assignOwner = () => {
  if (mappingPending.value || !optionsReady.value || (actionForm.owner_id && !ownerOptions.value.some(owner => owner.id === actionForm.owner_id))) return false
  return performAction(assignQualityFailureCluster, { owner_id: actionForm.owner_id || null })
}
const createDefect = () => {
  if (!scopeReady.value || !optionsReady.value || selected.value?.defect || actionForm.defect_id) return false
  return performAction(createQualityFailureDefect, { title: actionForm.title }, 'qualityIntelligence.clusters.defectCreated')
}
const linkDefect = () => {
  if (!scopeReady.value || !optionsReady.value || !defectOptions.value.some(defect => defect.id === actionForm.defect_id)) return false
  return performAction(linkQualityFailureDefect, { defect_id: actionForm.defect_id })
}
onMounted(load)
onBeforeUnmount(() => { disposed = true; listRequest += 1; dialogGeneration += 1; optionRequest += 1; defectRequest += 1; historyRequest += 1 })
</script>

<style scoped>
.cluster-page { color: #101828; padding: 24px; }
.page-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; margin-bottom: 18px; }
.page-header h1 { margin: 0; font-size: 24px; }
.eyebrow { margin: 0 0 6px; color: #2f6bff; font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
.subtitle { margin: 7px 0 0; color: #667085; }
.filter-card { margin-bottom: 16px; }
.state-alert { margin-bottom: 16px; }
.pagination-row { display: flex; justify-content: flex-end; padding-top: 18px; }
.history-note { margin-top: 4px; color: #667085; white-space: normal; }
.history-evidence { display: grid; gap: 3px; margin-top: 6px; white-space: normal; overflow-wrap: anywhere; }
.el-select { width: 100%; }
@media (max-width: 768px) { .page-header { flex-direction: column; } }
</style>
