<template>
  <div class="source-bindings-page">
    <div class="page-header">
      <div>
        <h1>{{ $t('execution.sourceBindings.title') }}</h1>
        <p>{{ $t('execution.sourceBindings.subtitle') }}</p>
      </div>
      <div class="header-actions">
        <el-button @click="load">{{ $t('common.refresh') }}</el-button>
        <el-button v-if="writableProjects.length" type="primary" @click="openCreate">{{ $t('execution.sourceBindings.create') }}</el-button>
      </div>
    </div>

    <el-card shadow="never" class="filter-card">
      <el-form :inline="true" @submit.prevent="applyFilters">
        <el-form-item :label="$t('execution.sourceBindings.projectId')">
          <el-select v-model="projectFilter" clearable filterable :placeholder="message('execution.sourceBindings.selectProject', 'Select a project')">
            <el-option v-for="item in projects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.sourceBindings.sourceType')">
          <el-select v-model="sourceFilter" clearable :placeholder="$t('execution.sourceBindings.allSources')">
            <el-option v-for="item in sourceTypes" :key="item" :label="sourceLabel(item)" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="applyFilters">{{ $t('common.search') }}</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card shadow="never">
      <el-table :data="bindings" v-loading="loading" row-key="id">
        <el-table-column :label="$t('execution.sourceBindings.projectId')" width="180">
          <template #default="scope">{{ projectName(scope.row.project) }}</template>
        </el-table-column>
        <el-table-column :label="$t('execution.sourceBindings.sourceType')" width="110">
          <template #default="scope">{{ sourceLabel(scope.row.source_type) }}</template>
        </el-table-column>
        <el-table-column prop="source_id" :label="$t('execution.sourceBindings.sourceId')" min-width="220" show-overflow-tooltip />
        <el-table-column prop="source_project_id" :label="$t('execution.sourceBindings.sourceProject')" min-width="130" show-overflow-tooltip />
        <el-table-column :label="$t('execution.sourceBindings.enabled')" width="110">
          <template #default="scope">
            <el-tag :type="scope.row.enabled ? 'success' : 'info'">{{ scope.row.enabled ? $t('execution.sourceBindings.enabledState') : $t('execution.sourceBindings.disabledState') }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('execution.sourceBindings.readiness')" width="150">
          <template #default="scope"><el-tag :type="statusType(scope.row.executor_status)">{{ statusLabel(scope.row.executor_status) }}</el-tag></template>
        </el-table-column>
        <el-table-column :label="$t('execution.sourceBindings.route')" width="105">
          <template #default="scope">{{ scope.row.route_configured ? $t('execution.sourceBindings.configured') : $t('execution.sourceBindings.missing') }}</template>
        </el-table-column>
        <el-table-column :label="$t('execution.sourceBindings.actions')" width="170" fixed="right">
          <template #default="scope">
            <el-button v-if="scope.row.can_write === true" link type="primary" @click="openEdit(scope.row)">{{ $t('common.edit') }}</el-button>
            <el-button v-if="scope.row.can_write === true && scope.row.enabled" link type="warning" @click="disable(scope.row)">{{ $t('execution.sourceBindings.disable') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="pagination">
        <el-pagination
          :current-page="pagination.page"
          :page-size="pagination.pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next, jumper"
          @current-change="changePage"
          @size-change="changePageSize"
        />
      </div>
      <el-empty v-if="!loading && bindings.length === 0" :description="$t('execution.sourceBindings.empty')" />
    </el-card>

    <el-dialog v-model="dialogVisible" :title="editing ? $t('execution.sourceBindings.edit') : $t('execution.sourceBindings.create')" width="660px" destroy-on-close>
      <el-form :model="form" label-width="170px">
        <el-form-item :label="$t('execution.sourceBindings.projectId')" required>
          <el-select v-model="form.project" clearable filterable :placeholder="message('execution.sourceBindings.selectProject', 'Select a project')">
            <el-option v-for="item in writableProjects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.sourceBindings.sourceType')" required>
          <el-select v-model="form.source_type" @change="changeSourceType">
            <el-option v-for="item in sourceTypes" :key="item" :label="sourceLabel(item)" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.sourceBindings.sourceProject')" required>
          <el-select
            v-model="form.source_project_id"
            clearable
            filterable
            remote
            :remote-method="searchCatalogProjects"
            :loading="catalogProjectsLoading"
            :disabled="catalogProjects.length === 0"
            :placeholder="message('execution.sourceBindings.selectSourceProject', 'Search native source projects')"
            @change="changeSourceProject"
          >
            <el-option v-for="item in catalogProjects" :key="item.id" :label="item.name" :value="String(item.id)" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.sourceBindings.sourceId')" required>
          <el-select
            v-model="form.source_id"
            clearable
            filterable
            remote
            :remote-method="searchCatalogSources"
            :loading="catalogSourcesLoading"
            :disabled="!form.source_project_id"
            :placeholder="message('execution.sourceBindings.selectSource', 'Search native sources')"
          >
            <el-option v-for="item in catalogSources" :key="item.id" :label="item.label" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-alert
          v-if="form.source_type === 'api'"
          class="environment-note"
          type="info"
          :closable="false"
          :title="message('execution.sourceBindings.nativeEnvironment', 'Native environment (authoritative)')"
          :description="selectedSource?.environment?.name || (catalogHasMore ? message('execution.sourceBindings.nativeEnvironmentUnresolved', 'Native environment could not be resolved from the truncated catalog') : message('execution.sourceBindings.noNativeEnvironment', 'No native environment configured'))"
        />
        <el-alert
          v-if="catalogHasMore"
          class="environment-note"
          type="warning"
          :closable="false"
          :title="message('execution.sourceBindings.catalogTruncated', 'More entries are available. Search to narrow the catalog results.')"
        />
        <el-form-item :label="$t('execution.sourceBindings.metadata')">
          <div class="metadata-field">
            <p>{{ message('execution.sourceBindings.metadataHint', 'Binding metadata is descriptive only. It does not override native source settings or the API suite environment.') }}</p>
            <el-input v-model="form.metadataText" type="textarea" :rows="5" placeholder="{}" />
          </div>
        </el-form-item>
        <el-form-item :label="$t('execution.sourceBindings.enabled')">
          <el-switch v-model="form.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" :disabled="!isWritableProject(form.project) || (editing && !editingWritable) || !form.source_project_id || !form.source_id" @click="save">{{ $t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createExecutionSourceBinding,
  disableExecutionSourceBinding,
  listExecutionProjects,
  listExecutionSourceBindings,
  listExecutionSourceCatalog,
  updateExecutionSourceBinding,
} from '@/api/executions'

const sourceTypes = ['api', 'ui', 'app', 'performance']
const { t } = useI18n()
const bindings = ref([])
const projects = ref([])
const writableProjects = computed(() => projects.value.filter(item => item.can_write === true))
const loading = ref(false)
const pagination = ref({ page: 1, pageSize: 20, total: 0 })
let loadRequestId = 0
let catalogProjectsRequestId = 0
let catalogSourcesRequestId = 0
let dialogLoadSequence = 0
const saving = ref(false)
const dialogVisible = ref(false)
const editing = ref(null)
const editingWritable = ref(false)
const projectFilter = ref(null)
const sourceFilter = ref('')
const catalogProjects = ref([])
const catalogSources = ref([])
const catalogProjectsLoading = ref(false)
const catalogSourcesLoading = ref(false)
const catalogHasMore = ref(false)
const catalogProjectSearch = ref('')
const catalogSourceSearch = ref('')
const form = ref({ project: null, source_type: 'api', source_id: '', source_project_id: '', metadataText: '{}', enabled: true })
const selectedSource = computed(() => catalogSources.value.find(item => item.id === form.value.source_id) || null)

const pageData = response => {
  const data = response.data || {}
  const results = data.results || (Array.isArray(data) ? data : [])
  return { results, total: Number(data.count ?? results.length) }
}
const sourceLabel = value => ({ api: 'API', ui: 'UI', app: 'APP', performance: 'Performance' }[value] || value || '-')
const statusLabel = value => ({ ready: 'Ready', unsupported: 'Unsupported', disabled_binding: 'Disabled', missing_binding: 'Missing binding', invalid_binding: 'Invalid source' }[value] || value || '-')
const statusType = value => ({ ready: 'success', unsupported: 'warning', disabled_binding: 'info', missing_binding: 'danger', invalid_binding: 'danger' }[value] || 'info')
const projectName = id => projects.value.find(item => Number(item.id) === Number(id))?.name || id || '-'
const isWritableProject = id => writableProjects.value.some(item => String(item.id) === String(id))
const message = (key, fallback) => {
  const translated = t(key)
  return translated === key ? fallback : translated
}

const loadProjects = async () => {
  try {
    const pageSize = 100
    const response = await listExecutionProjects({ page_size: pageSize, page: 1 })
    const data = response.data || {}
    if (Array.isArray(data)) {
      projects.value = data
      return
    }
    const results = data.results || []
    const pageCount = Math.ceil(Number(data.count ?? results.length) / pageSize)
    for (let page = 2; page <= pageCount; page += 1) {
      const next = await listExecutionProjects({ page_size: pageSize, page })
      const nextData = next.data || {}
      if (Array.isArray(nextData)) break
      results.push(...(nextData.results || []))
    }
    projects.value = results
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || 'Failed to load accessible projects')
  }
}

const load = async () => {
  const requestId = ++loadRequestId
  const pageSize = pagination.value.pageSize
  let page = pagination.value.page
  const filters = {
    project: projectFilter.value || undefined,
    source_type: sourceFilter.value || undefined,
    ordering: 'project,source_type,source_id,id',
  }
  loading.value = true
  try {
    const fetchPage = currentPage => listExecutionSourceBindings({ ...filters, page: currentPage, page_size: pageSize })
    let response = await fetchPage(page)
    if (requestId !== loadRequestId) return
    let { results, total } = pageData(response)
    const lastPage = Math.max(1, Math.ceil(total / pageSize))
    if (page > lastPage) {
      page = lastPage
      pagination.value.page = page
      response = await fetchPage(page)
      if (requestId !== loadRequestId) return
      const nextPageData = pageData(response)
      results = nextPageData.results
      total = nextPageData.total
    }
    bindings.value = results
    pagination.value.total = total
  } catch (error) {
    if (requestId === loadRequestId) ElMessage.error(error.response?.data?.detail || 'Failed to load source bindings')
  } finally {
    if (requestId === loadRequestId) loading.value = false
  }
}

const applyFilters = () => { pagination.value.page = 1; load() }
const changePage = page => { if (page === pagination.value.page) return; pagination.value.page = page; load() }
const changePageSize = pageSize => { pagination.value.pageSize = pageSize; pagination.value.page = 1; load() }

const resetForm = () => {
  form.value = {
    project: projectFilter.value ? Number(projectFilter.value) : null,
    source_type: 'api', source_id: '', source_project_id: '', metadataText: '{}', enabled: true,
  }
  catalogProjectSearch.value = ''
  catalogSourceSearch.value = ''
  catalogProjects.value = []
  catalogSources.value = []
  catalogHasMore.value = false
  catalogProjectsRequestId += 1
  catalogSourcesRequestId += 1
  catalogProjectsLoading.value = false
  catalogSourcesLoading.value = false
}

const loadCatalogProjects = async (search = catalogProjectSearch.value) => {
  const requestId = ++catalogProjectsRequestId
  const sourceType = form.value.source_type
  const selectedProject = catalogProjects.value.find(item => String(item.id) === String(form.value.source_project_id))
  catalogProjectsLoading.value = true
  catalogHasMore.value = false
  try {
    const response = await listExecutionSourceCatalog({ source_type: sourceType, search: search || undefined, limit: 500 })
    if (requestId !== catalogProjectsRequestId || sourceType !== form.value.source_type) return
    const data = response.data || {}
    const results = [...(data.projects || [])]
    if (selectedProject && !results.some(item => String(item.id) === String(selectedProject.id))) results.unshift(selectedProject)
    catalogProjects.value = results
    catalogHasMore.value = Boolean(data.has_more_projects)
  } catch (error) {
    if (requestId === catalogProjectsRequestId) {
      catalogProjects.value = []
      ElMessage.error(error.response?.data?.detail || 'Failed to load native source projects')
    }
  } finally {
    if (requestId === catalogProjectsRequestId) catalogProjectsLoading.value = false
  }
}

const searchCatalogProjects = search => {
  catalogProjectSearch.value = String(search || '').trim()
  return loadCatalogProjects(catalogProjectSearch.value)
}

const loadCatalogSources = async (search = catalogSourceSearch.value) => {
  const requestId = ++catalogSourcesRequestId
  const sourceType = form.value.source_type
  const sourceProjectId = form.value.source_project_id
  const selected = catalogSources.value.find(item => item.id === form.value.source_id)
  catalogHasMore.value = false
  if (!sourceProjectId) {
    catalogSources.value = []
    catalogSourcesLoading.value = false
    return
  }
  catalogSourcesLoading.value = true
  try {
    const response = await listExecutionSourceCatalog({
      source_type: sourceType,
      source_project_id: sourceProjectId,
      search: search || undefined,
      limit: 500,
    })
    if (requestId !== catalogSourcesRequestId || sourceType !== form.value.source_type || sourceProjectId !== form.value.source_project_id) return
    const data = response.data || {}
    const results = [...(data.sources || [])]
    if (selected && !results.some(item => item.id === selected.id)) results.unshift(selected)
    catalogSources.value = results
    catalogHasMore.value = Boolean(data.has_more_sources)
  } catch (error) {
    if (requestId === catalogSourcesRequestId) ElMessage.error(error.response?.data?.detail || 'Failed to load native sources')
  } finally {
    if (requestId === catalogSourcesRequestId) catalogSourcesLoading.value = false
  }
}

const searchCatalogSources = search => {
  catalogSourceSearch.value = String(search || '').trim()
  return loadCatalogSources(catalogSourceSearch.value)
}

const changeSourceProject = () => {
  form.value.source_id = ''
  catalogSourceSearch.value = ''
  catalogSources.value = []
  catalogSourcesRequestId += 1
  catalogSourcesLoading.value = false
  return loadCatalogSources()
}

const changeSourceType = async () => {
  form.value.source_project_id = ''
  form.value.source_id = ''
  catalogProjectSearch.value = ''
  catalogSourceSearch.value = ''
  catalogSources.value = []
  catalogSourcesRequestId += 1
  catalogSourcesLoading.value = false
  return loadCatalogProjects('')
}

const openCreate = async () => {
  if (!writableProjects.value.length) return
  const sequence = ++dialogLoadSequence
  editing.value = null
  editingWritable.value = false
  resetForm()
  dialogVisible.value = true
  await loadCatalogProjects('')
  if (sequence !== dialogLoadSequence) return
}

const openEdit = async row => {
  if (row?.can_write !== true) return
  const sequence = ++dialogLoadSequence
  editing.value = row.id
  editingWritable.value = true
  form.value = {
    project: row.project,
    source_type: row.source_type,
    source_id: row.source_id,
    source_project_id: String(row.source_project_id || ''),
    metadataText: JSON.stringify(row.metadata || {}, null, 2),
    enabled: row.enabled,
  }
  catalogProjectSearch.value = ''
  catalogSourceSearch.value = ''
  catalogProjects.value = []
  catalogSources.value = []
  catalogHasMore.value = false
  catalogSourcesRequestId += 1
  catalogSourcesLoading.value = false
  dialogVisible.value = true
  await loadCatalogProjects('')
  if (sequence !== dialogLoadSequence || editing.value !== row.id) return
  if (form.value.source_project_id) {
    await loadCatalogSources('')
    if (sequence !== dialogLoadSequence || editing.value !== row.id) return
  }
}

const save = async () => {
  if (saving.value || !isWritableProject(form.value.project) || (editing.value && !editingWritable.value)) return
  let metadata
  try {
    metadata = JSON.parse(form.value.metadataText || '{}')
  } catch {
    ElMessage.warning('Metadata must be a valid JSON object')
    return
  }
  if (!metadata || Array.isArray(metadata) || typeof metadata !== 'object') {
    ElMessage.warning('Metadata must be a JSON object')
    return
  }
  saving.value = true
  try {
    const payload = {
      project: form.value.project,
      source_type: form.value.source_type,
      source_id: form.value.source_id,
      source_project_id: form.value.source_project_id,
      metadata,
      enabled: form.value.enabled,
    }
    if (editing.value) await updateExecutionSourceBinding(editing.value, payload)
    else await createExecutionSourceBinding(payload)
    dialogVisible.value = false
    ElMessage.success('Source binding saved')
    await load()
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || 'Failed to save source binding')
  } finally {
    saving.value = false
  }
}

const disable = async row => {
  if (row?.can_write !== true) return
  try {
    await ElMessageBox.confirm('Disabling this binding prevents unified execution from using the source. Continue?', 'Confirm', { type: 'warning' })
    await disableExecutionSourceBinding(row.id)
    ElMessage.success('Source binding disabled')
    await load()
  } catch (error) {
    if (error !== 'cancel') ElMessage.error(error.response?.data?.detail || 'Failed to disable source binding')
  }
}

onMounted(() => { loadProjects(); load() })
</script>

<style scoped>
.source-bindings-page { padding: 24px; }
.page-header { display: flex; justify-content: space-between; align-items: flex-start; gap: 18px; margin-bottom: 18px; }
.page-header h1 { margin: 0; font-size: 24px; }
.page-header p { margin: 8px 0 0; color: var(--el-text-color-secondary); }
.header-actions { display: flex; gap: 10px; }
.filter-card { margin-bottom: 16px; }
.pagination { display: flex; justify-content: flex-end; margin-top: 16px; }
.environment-note { margin: 0 0 16px 170px; max-width: calc(100% - 170px); }
.metadata-field { width: 100%; }
.metadata-field p { margin: 0 0 8px; color: var(--el-text-color-secondary); font-size: 13px; }
@media (max-width: 720px) {
  .page-header { flex-direction: column; }
  .environment-note { margin-left: 0; max-width: 100%; }
}
</style>
