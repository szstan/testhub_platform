<template>
  <div class="dataset-view">
    <div class="page-header">
      <div>
        <h1>{{ $t('execution.datasets.title') }}</h1>
        <p>{{ $t('execution.datasets.subtitle') }}</p>
      </div>
      <el-button v-if="tab === 'datasets'" type="primary" @click="openDatasetCreate">{{ $t('execution.datasets.create') }}</el-button>
      <el-button v-else-if="tab === 'fixtures'" type="primary" @click="openFixtureCreate()">{{ $t('execution.datasets.prepareFixture') }}</el-button>
      <el-button v-else-if="tab === 'matrices'" type="primary" :loading="datasetOptionsLoading" :disabled="matrixPermissionDenied || !datasetOptions.length" @click="openMatrixCreate">{{ $t('execution.datasets.createMatrix') }}</el-button>
    </div>
    <el-tabs v-model="tab" @tab-change="handleTabChange">
      <el-tab-pane :label="$t('execution.datasets.datasets')" name="datasets">
        <el-card shadow="never"><el-table :data="datasets" v-loading="datasetsLoading">
          <el-table-column prop="name" :label="$t('execution.datasets.name')" />
          <el-table-column prop="project" :label="$t('execution.datasets.project')" />
          <el-table-column prop="variants_count" :label="$t('execution.datasets.variants')" />
          <el-table-column prop="enabled" :label="$t('execution.datasets.enabled')" />
          <el-table-column :label="$t('execution.datasets.expiresAt')" min-width="170">
            <template #default="{ row }">
              <span>{{ formatDate(row.expires_at) || $t('execution.datasets.noExpiry') }}</span>
              <el-tag v-if="row.is_expired" type="danger" size="small">{{ $t('execution.datasets.expired') }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('execution.datasets.actions')" width="190" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="editDataset(row)">{{ $t('common.edit') }}</el-button>
              <el-button link type="primary" :disabled="!row.enabled || row.is_expired" @click="openFixtureCreate(row.id)">{{ $t('execution.datasets.prepareFixture') }}</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="pagination">
          <el-pagination
            :current-page="datasetPagination.page"
            :page-size="datasetPagination.pageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="datasetPagination.total"
            layout="total, sizes, prev, pager, next, jumper"
            @current-change="changeDatasetPage"
            @size-change="changeDatasetPageSize"
          />
        </div>
        <el-empty v-if="!datasetsLoading && !datasets.length" :description="$t('execution.datasets.empty')" />
      </el-card>
      </el-tab-pane>
      <el-tab-pane :label="$t('execution.datasets.fixtures')" name="fixtures">
        <el-alert :title="$t('execution.datasets.fixtureBoundary')" type="info" :closable="false" class="matrix-alert" />
        <el-form :inline="true" class="fixture-filter">
          <el-form-item :label="$t('execution.datasets.projectId')"><el-input-number v-model="fixtureFilters.project" :min="1" :controls="false" clearable /></el-form-item>
          <el-form-item :label="$t('execution.datasets.fixtureStatus')">
            <el-select v-model="fixtureFilters.status" clearable :placeholder="$t('execution.datasets.allFixtureStatuses')">
              <el-option v-for="status in fixtureStatuses" :key="status" :label="fixtureStatusLabel(status)" :value="status" />
            </el-select>
          </el-form-item>
          <el-button type="primary" @click="changeFixtureFilters">{{ $t('common.search') }}</el-button>
        </el-form>
        <el-alert v-if="fixturesLoadError" type="error" :title="$t('execution.datasets.loadFixturesFailed')" show-icon :closable="false">
          <el-button link type="primary" @click="loadFixtures">{{ $t('execution.datasets.retry') }}</el-button>
        </el-alert>
        <el-table :data="fixtures" v-loading="fixturesLoading" row-key="id">
          <el-table-column prop="run_id" :label="$t('execution.datasets.runId')" min-width="160" />
          <el-table-column :label="$t('execution.datasets.dataset')" min-width="150"><template #default="{ row }">{{ datasetName(row.dataset) }}</template></el-table-column>
          <el-table-column prop="project" :label="$t('execution.datasets.project')" width="90" />
          <el-table-column :label="$t('execution.datasets.fixtureStatus')" width="150"><template #default="{ row }">{{ fixtureStatusLabel(row.status) }}</template></el-table-column>
          <el-table-column :label="$t('execution.datasets.references')" min-width="260"><template #default="{ row }">{{ formatReferences(row.references) }}</template></el-table-column>
          <el-table-column :label="$t('execution.datasets.actions')" width="170" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.cleanup_required && ['created', 'skipped'].includes(row.status)"
                link
                type="warning"
                :loading="cleanupSavingId === row.id"
                @click="confirmFixtureCleanup(row)"
              >{{ $t('execution.datasets.confirmCleanup') }}</el-button>
              <span v-else>{{ row.cleanup_required ? $t('execution.datasets.confirmationUnavailable') : $t('execution.datasets.noCleanupPending') }}</span>
            </template>
          </el-table-column>
          <template #empty><el-empty :description="fixturesLoading ? '' : $t('execution.datasets.noFixtures')" /></template>
        </el-table>
        <div class="pagination">
          <el-pagination
            :current-page="fixturePagination.page"
            :page-size="fixturePagination.pageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="fixturePagination.total"
            layout="total, sizes, prev, pager, next, jumper"
            @current-change="changeFixturePage"
            @size-change="changeFixturePageSize"
          />
        </div>
      </el-tab-pane>
      <el-tab-pane :label="$t('execution.datasets.plugins')" name="plugins">
        <el-card shadow="never"><el-table :data="plugins" v-loading="pluginsLoading">
          <el-table-column prop="name" :label="$t('execution.datasets.name')" />
          <el-table-column prop="version" :label="$t('execution.datasets.version')" />
          <el-table-column prop="kind" :label="$t('execution.datasets.kind')" />
          <el-table-column prop="enabled" :label="$t('execution.datasets.enabled')" />
          <el-table-column prop="capabilities" :label="$t('execution.datasets.capabilities')" />
        </el-table>
        <div class="pagination">
          <el-pagination
            :current-page="pluginPagination.page"
            :page-size="pluginPagination.pageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="pluginPagination.total"
            layout="total, sizes, prev, pager, next, jumper"
            @current-change="changePluginPage"
            @size-change="changePluginPageSize"
          />
        </div></el-card>
      </el-tab-pane>
      <el-tab-pane :label="$t('execution.datasets.dataMatrices')" name="matrices">
        <el-alert v-if="matrixError" :title="matrixError" :type="matrixPermissionDenied ? 'warning' : 'error'" show-icon :closable="false" class="matrix-alert">
          <template #default><el-button v-if="!matrixPermissionDenied" link type="primary" @click="loadMatrices">{{ $t('execution.datasets.retry') }}</el-button></template>
        </el-alert>
        <el-alert v-if="datasetOptionsError" :title="datasetOptionsError" :type="datasetOptionsPermissionDenied ? 'warning' : 'error'" show-icon :closable="false" class="matrix-alert">
          <template #default><el-button v-if="!datasetOptionsPermissionDenied" link type="primary" @click="retryDatasetOptions">{{ $t('execution.datasets.retry') }}</el-button></template>
        </el-alert>
        <el-alert v-if="!datasetOptions.length && !datasetOptionsLoading && !datasetOptionsError && !matrixLoading && !matrixError" :title="$t('execution.datasets.noDatasetOptions')" type="info" :closable="false" class="matrix-alert" />
        <el-form :inline="true" class="matrix-filter" @submit.prevent="loadMatrices">
          <el-form-item :label="$t('execution.datasets.dataset')">
            <el-select v-model="matrixDatasetFilter" clearable filterable :loading="datasetOptionsLoading" :placeholder="$t('execution.datasets.allDatasets')" @change="changeMatrixDataset">
              <el-option v-for="item in datasetOptions" :key="item.id" :label="`${item.name} (#${item.id})`" :value="item.id" />
            </el-select>
          </el-form-item>
          <el-button @click="loadMatrices">{{ $t('common.refresh') }}</el-button>
        </el-form>
        <el-table :data="matrices" v-loading="matrixLoading || datasetOptionsLoading" row-key="id">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="name" :label="$t('execution.datasets.name')" min-width="180" />
          <el-table-column :label="$t('execution.datasets.dataset')" min-width="170"><template #default="{ row }">{{ datasetName(row.dataset) }}</template></el-table-column>
          <el-table-column :label="$t('execution.datasets.columns')" width="100"><template #default="{ row }">{{ row.columns?.length || 0 }}</template></el-table-column>
          <el-table-column :label="$t('execution.datasets.rows')" width="100"><template #default="{ row }">{{ row.rows?.length || 0 }}</template></el-table-column>
          <el-table-column :label="$t('execution.datasets.enabled')" width="100"><template #default="{ row }"><el-tag :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? $t('execution.datasets.enabledState') : $t('execution.datasets.disabledState') }}</el-tag></template></el-table-column>
          <el-table-column :label="$t('execution.datasets.actions')" width="150" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" :disabled="matrixPermissionDenied" @click="openMatrixEdit(row)">{{ $t('common.edit') }}</el-button>
              <el-button link type="danger" :disabled="matrixPermissionDenied" @click="removeMatrix(row)">{{ $t('common.delete') }}</el-button>
            </template>
          </el-table-column>
          <template #empty><el-empty :description="matrixLoading || datasetOptionsLoading || datasetOptionsError ? '' : $t('execution.datasets.noMatrices')" /></template>
        </el-table>
        <div class="pagination">
          <el-pagination
            v-model:current-page="matrixPagination.page"
            v-model:page-size="matrixPagination.pageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="matrixPagination.total"
            layout="total, sizes, prev, pager, next, jumper"
            @current-change="loadMatrices"
            @size-change="changeMatrixPageSize"
          />
        </div>
      </el-tab-pane>
    </el-tabs>
    <el-dialog v-model="dialogVisible" :title="editingDataset ? $t('execution.datasets.editDataset') : $t('execution.datasets.create')" width="560px">
      <el-form :model="form" label-width="120px">
        <el-form-item :label="$t('execution.datasets.name')"><el-input v-model="form.name" /></el-form-item>
        <el-form-item :label="$t('execution.datasets.projectId')"><el-input-number v-model="form.project" :min="1" :controls="false" :disabled="Boolean(editingDataset)" /></el-form-item>
        <el-form-item v-if="!editingDataset" :label="$t('execution.datasets.matrix')"><el-input v-model="form.matrix_text" type="textarea" :rows="5" placeholder='{"browser":["chrome","firefox"]}' /></el-form-item>
        <el-form-item v-if="!editingDataset" :label="$t('execution.datasets.secretRefs')"><el-input v-model="form.secret_refs_text" :placeholder="$t('execution.datasets.secretRefsHint')" /></el-form-item>
        <el-form-item :label="$t('execution.datasets.expiresAt')"><el-date-picker v-model="form.expires_at" type="datetime" clearable :placeholder="$t('execution.datasets.noExpiry')" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="dialogVisible = false">{{ $t('common.cancel') }}</el-button><el-button type="primary" :loading="saving" @click="saveDataset">{{ $t('common.save') }}</el-button></template>
    </el-dialog>
    <el-dialog v-model="fixtureDialogVisible" :title="$t('execution.datasets.prepareFixture')" width="620px" destroy-on-close>
      <el-form label-position="top">
        <el-form-item :label="$t('execution.datasets.projectId')" required><el-input-number v-model="fixtureForm.project" :min="1" :controls="false" /></el-form-item>
        <el-form-item :label="$t('execution.datasets.dataset')">
          <el-select v-model="fixtureForm.dataset" filterable clearable :loading="datasetOptionsLoading" @change="onFixtureDatasetChange">
            <el-option v-for="item in datasetOptions.filter(dataset => dataset.enabled && !dataset.is_expired)" :key="item.id" :label="`${item.name} (#${item.id})`" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.datasets.runId')" required><el-input v-model="fixtureForm.run_id" maxlength="128" /></el-form-item>
        <el-form-item :label="$t('execution.datasets.references')"><el-input v-model="fixtureForm.referencesText" type="textarea" :rows="6" spellcheck="false" placeholder='{"users":["user-123"]}' /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="fixtureDialogVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="fixtureSaving" @click="prepareFixture">{{ $t('execution.datasets.prepareFixture') }}</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="matrixDialogVisible" :title="editingMatrix ? $t('execution.datasets.editMatrix') : $t('execution.datasets.createMatrix')" width="680px" destroy-on-close>
      <el-form label-position="top">
        <el-form-item :label="$t('execution.datasets.dataset')" required>
          <el-select v-model="matrixForm.dataset" filterable :loading="datasetOptionsLoading" :placeholder="$t('execution.datasets.selectDataset')">
            <el-option v-for="item in datasetOptions" :key="item.id" :label="`${item.name} (#${item.id})`" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.datasets.name')" required><el-input v-model="matrixForm.name" maxlength="160" /></el-form-item>
        <el-form-item :label="$t('execution.datasets.columns')"><el-input v-model="matrixForm.columnsText" type="textarea" :rows="4" spellcheck="false" placeholder='["browser", "region"]' /></el-form-item>
        <el-form-item :label="$t('execution.datasets.rows')"><el-input v-model="matrixForm.rowsText" type="textarea" :rows="8" spellcheck="false" placeholder='[{"browser":"chrome","region":"us-east"}]' /></el-form-item>
        <el-form-item :label="$t('execution.datasets.enabled')"><el-switch v-model="matrixForm.enabled" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="matrixDialogVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="matrixSaving" :disabled="matrixPermissionDenied" @click="saveMatrix">{{ $t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import {
  createExecutionDataMatrix,
  createExecutionDataset,
  deleteExecutionDataMatrix,
  listExecutionDataMatrices,
  listExecutionDatasets,
  listExecutionFixtures,
  listExecutionPlugins,
  prepareExecutionFixture,
  confirmExecutionFixtureCleanup,
  updateExecutionDataMatrix,
  updateExecutionDataset,
} from '@/api/executions'

const { t } = useI18n()
const tab = ref('datasets')
const datasetsLoading = ref(false)
const pluginsLoading = ref(false)
const saving = ref(false)
const dialogVisible = ref(false)
const editingDataset = ref(null)
const datasets = ref([])
const plugins = ref([])
const fixtures = ref([])
const fixturesLoading = ref(false)
const fixturesLoadError = ref(false)
const fixturePagination = ref({ page: 1, pageSize: 20, total: 0 })
const fixtureFilters = reactive({ project: null, status: '' })
const fixtureStatuses = ['created', 'cleaning', 'cleaned', 'skipped', 'failed', 'confirmed']
const cleanupTarget = ref(null)
const fixtureSaving = ref(false)
const fixtureDialogVisible = ref(false)
const cleanupSavingId = ref(null)
const datasetPagination = ref({ page: 1, pageSize: 20, total: 0 })
const pluginPagination = ref({ page: 1, pageSize: 20, total: 0 })
const matrixPagination = ref({ page: 1, pageSize: 20, total: 0 })
const datasetOptions = ref([])
const datasetOptionsLoading = ref(false)
const datasetOptionsError = ref('')
const datasetOptionsPermissionDenied = ref(false)
const matrices = ref([])
const matrixLoading = ref(false)
const matrixSaving = ref(false)
const matrixDialogVisible = ref(false)
const matrixError = ref('')
const matrixPermissionDenied = ref(false)
const matrixDatasetFilter = ref(null)
const editingMatrix = ref(null)
const matrixForm = ref({ dataset: null, name: '', columnsText: '[]', rowsText: '[]', enabled: true })
let matrixRequestId = 0
let datasetRequestId = 0
let datasetOptionsRequestId = 0
let pluginRequestId = 0
let fixtureRequestId = 0
const form = ref({ name: '', project: null, matrix_text: '{}', secret_refs_text: '', expires_at: null })
const fixtureForm = ref({ project: null, dataset: null, run_id: '', referencesText: '{}' })

const pageData = response => {
  const data = response.data || {}
  const results = data.results || (Array.isArray(data) ? data : [])
  return { results, total: Number(data.count ?? results.length) }
}

const loadDatasets = async () => {
  const requestId = ++datasetRequestId
  const pageSize = datasetPagination.value.pageSize
  let page = datasetPagination.value.page
  datasetsLoading.value = true
  try {
    const fetchPage = currentPage => listExecutionDatasets({ page: currentPage, page_size: pageSize, ordering: 'project,name' })
    let response = await fetchPage(page)
    if (requestId !== datasetRequestId) return
    let { results, total } = pageData(response)
    const lastPage = Math.max(1, Math.ceil(total / pageSize))
    if (page > lastPage) {
      page = lastPage
      datasetPagination.value.page = page
      response = await fetchPage(page)
      if (requestId !== datasetRequestId) return
      const nextPageData = pageData(response)
      results = nextPageData.results
      total = nextPageData.total
    }
    datasets.value = results
    datasetPagination.value.total = total
  } catch (error) {
    if (requestId === datasetRequestId) ElMessage.error(error.response?.data?.detail || '加载数据集失败')
  } finally {
    if (requestId === datasetRequestId) datasetsLoading.value = false
  }
}

const loadFixtures = async () => {
  const requestId = ++fixtureRequestId
  const filterSnapshot = { project: fixtureFilters.project, status: fixtureFilters.status }
  const pageSize = fixturePagination.value.pageSize
  let page = fixturePagination.value.page
  const isCurrent = expectedPage => requestId === fixtureRequestId
    && String(fixtureFilters.project ?? '') === String(filterSnapshot.project ?? '')
    && fixtureFilters.status === filterSnapshot.status
    && fixturePagination.value.pageSize === pageSize
    && fixturePagination.value.page === expectedPage
  const fetchPage = currentPage => {
    const params = { page: currentPage, page_size: pageSize, ordering: '-created_at,-id' }
    if (filterSnapshot.project != null && filterSnapshot.project !== '') params.project = filterSnapshot.project
    if (filterSnapshot.status) params.status = filterSnapshot.status
    return listExecutionFixtures(params)
  }

  fixtures.value = []
  if (page === 1) fixturePagination.value.total = 0
  fixturesLoadError.value = false
  fixturesLoading.value = true
  try {
    let response
    try {
      response = await fetchPage(page)
    } catch (error) {
      // DRF returns 404 when the last pending row on a later page is confirmed.
      if (!isCurrent(page) || page === 1 || error.response?.status !== 404) throw error
      page = 1
      fixturePagination.value.page = page
      response = await fetchPage(page)
    }
    if (!isCurrent(page)) return
    let { results, total } = pageData(response)
    const lastPage = Math.max(1, Math.ceil(total / pageSize))
    if (page > lastPage) {
      page = lastPage
      fixturePagination.value.page = page
      response = await fetchPage(page)
      if (!isCurrent(page)) return
      const lastPageData = pageData(response)
      results = lastPageData.results
      total = lastPageData.total
    }
    fixtures.value = results
    fixturePagination.value.total = total
  } catch (error) {
    if (isCurrent(page)) {
      fixturesLoadError.value = true
      ElMessage.error(error.response?.data?.detail || t('execution.datasets.loadFixturesFailed'))
    }
  } finally {
    if (requestId === fixtureRequestId) fixturesLoading.value = false
  }
}

const changeFixturePage = page => {
  if (page === fixturePagination.value.page) return
  fixturePagination.value.page = page
  return loadFixtures()
}
const changeFixturePageSize = pageSize => {
  if (pageSize === fixturePagination.value.pageSize) return
  fixturePagination.value.pageSize = pageSize
  fixturePagination.value.page = 1
  return loadFixtures()
}
const changeFixtureFilters = () => {
  fixturePagination.value.page = 1
  return loadFixtures()
}

const loadPlugins = async () => {
  const requestId = ++pluginRequestId
  const pageSize = pluginPagination.value.pageSize
  let page = pluginPagination.value.page
  pluginsLoading.value = true
  try {
    const fetchPage = currentPage => listExecutionPlugins({ page: currentPage, page_size: pageSize, ordering: 'name,version,id' })
    let response = await fetchPage(page)
    if (requestId !== pluginRequestId) return
    let { results, total } = pageData(response)
    const lastPage = Math.max(1, Math.ceil(total / pageSize))
    if (page > lastPage) {
      page = lastPage
      pluginPagination.value.page = page
      response = await fetchPage(page)
      if (requestId !== pluginRequestId) return
      const nextPageData = pageData(response)
      results = nextPageData.results
      total = nextPageData.total
    }
    plugins.value = results
    pluginPagination.value.total = total
  } catch (error) {
    if (requestId === pluginRequestId) ElMessage.error(error.response?.data?.detail || '加载插件失败')
  } finally {
    if (requestId === pluginRequestId) pluginsLoading.value = false
  }
}

const changeDatasetPage = page => { if (page === datasetPagination.value.page) return; datasetPagination.value.page = page; loadDatasets() }
const changeDatasetPageSize = pageSize => { datasetPagination.value.pageSize = pageSize; datasetPagination.value.page = 1; loadDatasets() }
const changePluginPage = page => { if (page === pluginPagination.value.page) return; pluginPagination.value.page = page; loadPlugins() }
const changePluginPageSize = pageSize => { pluginPagination.value.pageSize = pageSize; pluginPagination.value.page = 1; loadPlugins() }
const datasetName = id => id == null ? t('execution.datasets.dataset') : datasetOptions.value.find(item => Number(item.id) === Number(id))?.name || `#${id}`
const formatDate = value => {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString()
}
const formatReferences = value => JSON.stringify(value || {})
const fixtureStatusLabel = status => ({
  created: t('execution.datasets.statusCreated'),
  cleaning: t('execution.datasets.statusCleaning'),
  cleaned: t('execution.datasets.statusCleaned'),
  skipped: t('execution.datasets.statusSkipped'),
  failed: t('execution.datasets.statusFailed'),
  confirmed: t('execution.datasets.statusConfirmed'),
})[status] || '—'
const ensureDatasetOption = id => {
  if (id == null || datasetOptions.value.some(item => Number(item.id) === Number(id))) return
  datasetOptions.value = [...datasetOptions.value, { id, name: t('execution.datasets.dataset') }]
}
const retainSelectedDatasetOptions = options => {
  const selectedIds = [matrixDatasetFilter.value]
  if (matrixDialogVisible.value && matrixForm.value.dataset != null) selectedIds.push(matrixForm.value.dataset)
  for (const id of selectedIds) {
    if (id == null || options.some(item => Number(item.id) === Number(id))) continue
    const existing = datasetOptions.value.find(item => Number(item.id) === Number(id))
    options.push(existing || { id, name: t('execution.datasets.dataset') })
  }
  return options
}
const loadDatasetOptions = async () => {
  const requestId = ++datasetOptionsRequestId
  const pageSize = 100
  const pageConcurrency = 4
  datasetOptionsLoading.value = true
  datasetOptionsError.value = ''
  datasetOptionsPermissionDenied.value = false
  try {
    const fetchPage = page => listExecutionDatasets({ page, page_size: pageSize, ordering: 'project,name,id' })
    const response = await fetchPage(1)
    if (requestId !== datasetOptionsRequestId) return false
    const { results, total } = pageData(response)
    const options = [...results]
    const pageCount = Math.max(1, Math.ceil(total / pageSize))
    for (let firstPage = 2; firstPage <= pageCount; firstPage += pageConcurrency) {
      const pageNumbers = Array.from(
        { length: Math.min(pageConcurrency, pageCount - firstPage + 1) },
        (_, index) => firstPage + index,
      )
      const pages = await Promise.all(pageNumbers.map(fetchPage))
      if (requestId !== datasetOptionsRequestId) return false
      for (const pageResponse of pages) options.push(...pageData(pageResponse).results)
    }
    if (requestId !== datasetOptionsRequestId) return false
    datasetOptions.value = retainSelectedDatasetOptions(options)
    return true
  } catch (error) {
    if (requestId !== datasetOptionsRequestId) return false
    datasetOptionsError.value = [401, 403, 404].includes(error.response?.status)
      ? t('execution.datasets.permissionDenied')
      : error.response?.data?.detail || error.message || t('execution.datasets.loadFailed')
    datasetOptionsPermissionDenied.value = [401, 403, 404].includes(error.response?.status)
    return false
  } finally {
    if (requestId === datasetOptionsRequestId) datasetOptionsLoading.value = false
  }
}
const retryDatasetOptions = async () => {
  const loaded = await loadDatasetOptions()
  if (loaded) await loadMatrices()
  return loaded
}
const loadMatrices = async () => {
  const requestId = ++matrixRequestId
  matrixLoading.value = true
  matrixError.value = ''
  matrixPermissionDenied.value = false
  try {
    const pageSize = matrixPagination.value.pageSize
    let page = matrixPagination.value.page
    const params = { page, page_size: pageSize, ordering: 'dataset,name,id' }
    if (matrixDatasetFilter.value) params.dataset = matrixDatasetFilter.value
    let response = await listExecutionDataMatrices(params)
    if (requestId !== matrixRequestId) return
    let data = response.data || {}
    let rows = data.results || (Array.isArray(data) ? data : [])
    let total = Number(data.count ?? rows.length)
    const lastPage = Math.max(1, Math.ceil(total / pageSize))
    if (page > lastPage) {
      page = lastPage
      matrixPagination.value.page = page
      response = await listExecutionDataMatrices({ ...params, page })
      if (requestId !== matrixRequestId) return
      data = response.data || {}
      rows = data.results || (Array.isArray(data) ? data : [])
      total = Number(data.count ?? rows.length)
    }
    matrices.value = rows
    matrixPagination.value.total = total
  } catch (error) {
    if (requestId === matrixRequestId) {
      matrixError.value = [401, 403, 404].includes(error.response?.status)
        ? t('execution.datasets.permissionDenied')
        : error.response?.data?.detail || error.message || t('execution.datasets.loadFailed')
      matrixPermissionDenied.value = [401, 403, 404].includes(error.response?.status)
    }
  } finally {
    if (requestId === matrixRequestId) matrixLoading.value = false
  }
}
const changeMatrixDataset = () => { matrixPagination.value.page = 1; loadMatrices() }
const changeMatrixPageSize = pageSize => { matrixPagination.value.pageSize = pageSize; matrixPagination.value.page = 1; loadMatrices() }
const openMatrixCreate = () => {
  editingMatrix.value = null
  matrixForm.value = { dataset: matrixDatasetFilter.value, name: '', columnsText: '[]', rowsText: '[]', enabled: true }
  matrixDialogVisible.value = true
}
const openMatrixEdit = row => {
  editingMatrix.value = row.id
  ensureDatasetOption(row.dataset)
  matrixForm.value = { dataset: row.dataset, name: row.name, columnsText: JSON.stringify(row.columns || [], null, 2), rowsText: JSON.stringify(row.rows || [], null, 2), enabled: row.enabled }
  matrixDialogVisible.value = true
}
const saveMatrix = async () => {
  let columns
  let rows
  try {
    columns = JSON.parse(matrixForm.value.columnsText || '[]')
    rows = JSON.parse(matrixForm.value.rowsText || '[]')
    if (!Array.isArray(columns) || !Array.isArray(rows)) throw new Error('Both values must be arrays')
  } catch (error) {
    ElMessage.error(error.message === 'Both values must be arrays' ? t('execution.datasets.jsonArrayRequired') : t('execution.datasets.invalidMatrixJson'))
    return
  }
  if (!matrixForm.value.dataset || !matrixForm.value.name.trim()) {
    ElMessage.warning(t('execution.datasets.matrixRequired'))
    return
  }
  matrixSaving.value = true
  matrixError.value = ''
  try {
    const payload = { dataset: matrixForm.value.dataset, name: matrixForm.value.name.trim(), columns, rows, enabled: matrixForm.value.enabled }
    if (editingMatrix.value) await updateExecutionDataMatrix(editingMatrix.value, payload)
    else await createExecutionDataMatrix(payload)
    matrixDialogVisible.value = false
    await loadMatrices()
    ElMessage.success(t('execution.datasets.matrixSaved'))
  } catch (error) {
    matrixError.value = [401, 403, 404].includes(error.response?.status)
      ? t('execution.datasets.permissionDenied')
      : error.response?.data?.detail || error.message || t('execution.datasets.saveMatrixFailed')
    matrixPermissionDenied.value = [401, 403, 404].includes(error.response?.status)
  } finally {
    matrixSaving.value = false
  }
}
const removeMatrix = async row => {
  try {
    await ElMessageBox.confirm(t('execution.datasets.deleteMatrixConfirm', { name: row.name }), t('common.confirm'), { type: 'warning' })
    await deleteExecutionDataMatrix(row.id)
    matrixPagination.value.page = 1
    await loadMatrices()
    ElMessage.success(t('execution.datasets.matrixDeleted'))
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') {
      matrixError.value = [401, 403, 404].includes(error.response?.status)
        ? t('execution.datasets.permissionDenied')
        : error.response?.data?.detail || error.message || t('execution.datasets.deleteMatrixFailed')
      matrixPermissionDenied.value = [401, 403, 404].includes(error.response?.status)
    }
  }
}
const handleTabChange = name => {
  if (name === 'matrices') loadDatasetOptions().then(loaded => loaded && loadMatrices())
  if (name === 'fixtures') loadFixtures()
}
const load = () => Promise.all([loadDatasets(), loadPlugins(), loadDatasetOptions(), loadFixtures()])
const openDatasetCreate = () => {
  editingDataset.value = null
  form.value = { name: '', project: null, matrix_text: '{}', secret_refs_text: '', expires_at: null }
  dialogVisible.value = true
}
const editDataset = row => {
  editingDataset.value = row.id
  form.value = {
    name: row.name,
    project: row.project,
    matrix_text: '{}',
    secret_refs_text: '',
    expires_at: row.expires_at ? new Date(row.expires_at) : null,
  }
  dialogVisible.value = true
}
const saveDataset = async () => {
  if (!form.value.name.trim() || !form.value.project) {
    ElMessage.warning(t('execution.datasets.datasetRequired'))
    return
  }
  saving.value = true
  try {
    if (editingDataset.value) {
      await updateExecutionDataset(editingDataset.value, {
        name: form.value.name.trim(),
        expires_at: form.value.expires_at || null,
      })
    } else {
      await createExecutionDataset({
        name: form.value.name.trim(),
        project: form.value.project,
        matrix: JSON.parse(form.value.matrix_text || '{}'),
        secret_refs: form.value.secret_refs_text.split(',').map(item => item.trim()).filter(Boolean),
        expires_at: form.value.expires_at || null,
      })
    }
    dialogVisible.value = false
    await Promise.all([loadDatasets(), loadDatasetOptions()])
    ElMessage.success(t('execution.datasets.datasetSaved'))
  } catch (error) {
    const detail = error.response?.data?.detail || error.message || t('execution.datasets.saveDatasetFailed')
    ElMessage.error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  } finally {
    saving.value = false
  }
}
const openFixtureCreate = async datasetId => {
  if (!datasetOptions.value.length) await loadDatasetOptions()
  const selected = datasetOptions.value.find(item => Number(item.id) === Number(datasetId))
    || datasets.value.find(item => Number(item.id) === Number(datasetId))
  fixtureForm.value = {
    project: selected?.project ?? null,
    dataset: selected?.id ?? null,
    run_id: '',
    referencesText: '{}',
  }
  fixtureDialogVisible.value = true
}
const onFixtureDatasetChange = datasetId => {
  const selected = datasetOptions.value.find(item => Number(item.id) === Number(datasetId))
  fixtureForm.value.project = selected?.project ?? null
}
const prepareFixture = async () => {
  let references
  try {
    references = JSON.parse(fixtureForm.value.referencesText || '{}')
    if (!references || typeof references !== 'object' || Array.isArray(references)) throw new Error(t('execution.datasets.referencesMustBeObject'))
  } catch (error) {
    ElMessage.error(error.message || t('execution.datasets.invalidReferencesJson'))
    return
  }
  if (!fixtureForm.value.project || !fixtureForm.value.run_id.trim()) {
    ElMessage.warning(t('execution.datasets.fixtureRequired'))
    return
  }
  fixtureSaving.value = true
  try {
    await prepareExecutionFixture({
      project: fixtureForm.value.project,
      dataset: fixtureForm.value.dataset || null,
      run_id: fixtureForm.value.run_id.trim(),
      references,
    })
    fixtureDialogVisible.value = false
    await loadFixtures()
    ElMessage.success(t('execution.datasets.fixturePrepared'))
  } catch (error) {
    const detail = error.response?.data?.detail || error.message || t('execution.datasets.prepareFixtureFailed')
    ElMessage.error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  } finally {
    fixtureSaving.value = false
  }
}
const confirmFixtureCleanup = async row => {
  if (cleanupTarget.value || cleanupSavingId.value !== null || !row?.id
    || !row.cleanup_required || !['created', 'skipped'].includes(row.status)) return
  const target = { id: row.id, references: { ...(row.references || {}) } }
  cleanupTarget.value = target
  try {
    await ElMessageBox.confirm(
      t('execution.datasets.confirmCleanupPrompt', { references: formatReferences(target.references) }),
      t('common.confirm'),
      { type: 'warning', confirmButtonText: t('execution.datasets.confirmCleanup') },
    )
    if (cleanupTarget.value?.id !== target.id) return
    cleanupSavingId.value = target.id
    await confirmExecutionFixtureCleanup(target.id, { confirmed: true, references: target.references })
    if (cleanupTarget.value?.id !== target.id) return
    await loadFixtures()
    ElMessage.success(t('execution.datasets.cleanupRecorded'))
  } catch (error) {
    if (error !== 'cancel' && error !== 'close' && cleanupTarget.value?.id === target.id) {
      const detail = error.response?.data?.detail || error.message || t('execution.datasets.cleanupFailed')
      ElMessage.error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    }
  } finally {
    if (cleanupTarget.value?.id === target.id) {
      cleanupTarget.value = null
      cleanupSavingId.value = null
    }
  }
}
onMounted(load)
</script>

<style scoped>
.dataset-view { padding: 24px; }
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 18px; }
.page-header h1 { margin: 0; font-size: 24px; }
.page-header p { color: var(--el-text-color-secondary); }
.pagination { display: flex; justify-content: flex-end; margin-top: 16px; }
.matrix-filter { margin-bottom: 8px; }
.matrix-alert { margin-bottom: 12px; }
@media (max-width: 768px) { .page-header { gap: 12px; flex-direction: column; } }
</style>
