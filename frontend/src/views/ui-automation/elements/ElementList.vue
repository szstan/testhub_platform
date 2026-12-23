<template>
  <div class="page-container">
    <div class="page-header" style="display: flex; align-items: center;">
      <h1 class="page-title" style="margin-right: 20px; margin-bottom: 0;">{{ $t('uiAutomation.element.title') }}</h1>
      <el-select v-model="projectId" :placeholder="$t('uiAutomation.common.selectProject')" style="width: 200px; margin-right: 15px" @change="onProjectChange">
        <el-option v-for="project in projects" :key="project.id" :label="project.name" :value="project.id" />
      </el-select>
      <el-button type="primary" @click="handleShowCreateDialog">
        <el-icon><Plus /></el-icon>
        {{ $t('uiAutomation.element.newElement') }}
      </el-button>
    </div>
    <el-alert v-if="projectsLoadError" type="error" :closable="false" show-icon :title="$t('uiAutomation.project.messages.loadFailed')">
      <el-button link type="primary" @click="loadProjects">{{ $t('testcase.retry') }}</el-button>
    </el-alert>
    <el-alert v-if="elementsLoadError" type="error" :closable="false" show-icon :title="$t('uiAutomation.element.messages.loadFailed')">
      <el-button link type="primary" @click="loadElements">{{ $t('testcase.retry') }}</el-button>
    </el-alert>
    
    <div class="card-container">
      <div class="filter-bar">
        <el-row :gutter="20">
          <el-col :span="6">
            <el-input
              v-model="searchText"
              :placeholder="$t('uiAutomation.element.searchPlaceholder')"
              clearable
              @input="handleSearch"
            >
              <template #prefix>
                <el-icon><Search /></el-icon>
              </template>
            </el-input>
          </el-col>
          <el-col :span="4">
            <el-select v-model="strategyFilter" :placeholder="$t('uiAutomation.element.strategyFilter')" clearable @change="handleFilter">
              <el-option v-for="strategy in strategies" :key="strategy.id" :label="strategy.name" :value="strategy.id" />
            </el-select>
          </el-col>
          <el-col :span="4">
            <el-select v-model="pageFilter" :placeholder="$t('uiAutomation.element.pageFilter')" clearable @change="handleFilter">
              <el-option v-for="page in pages" :key="page" :label="page" :value="page" />
            </el-select>
          </el-col>
        </el-row>
      </div>
      
      <el-table :data="elements" v-loading="loading" style="width: 100%">
        <el-table-column type="selection" width="55" />
        <el-table-column prop="name" :label="$t('uiAutomation.element.elementName')" min-width="150">
          <template #default="{ row }">
            <el-link @click="showElementDetail(row.id)" type="primary">
              {{ row.name }}
            </el-link>
          </template>
        </el-table-column>
        <el-table-column prop="page" :label="$t('uiAutomation.element.page')" width="120" />
        <el-table-column prop="description" :label="$t('uiAutomation.common.description')" min-width="200" show-overflow-tooltip />
        <el-table-column :label="$t('uiAutomation.element.locatorStrategy')" width="100">
          <template #default="{ row }">
            {{ row.locator_strategy?.name || $t('uiAutomation.element.unknown') }}
          </template>
        </el-table-column>
        <el-table-column prop="locator_value" :label="$t('uiAutomation.element.locatorValue')" min-width="200" show-overflow-tooltip />
        <el-table-column prop="created_at" :label="$t('uiAutomation.common.createTime')" width="180" :formatter="formatDate" />
        <el-table-column prop="updated_at" :label="$t('uiAutomation.common.updateTime')" width="180" :formatter="formatDate" />
        <el-table-column :label="$t('uiAutomation.common.operation')" width="275" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" :disabled="loading" @click="showElementDetail(row)">
              <el-icon><View /></el-icon>
              {{ $t('uiAutomation.common.view') }}
            </el-button>
            <el-button size="small" :disabled="loading" @click="showLocatorImpact(row)">
              {{ $t('uiAutomation.element.impact.title') }}
            </el-button>
            <el-button size="small" :disabled="loading" @click="editElement(row)">
              <el-icon><Edit /></el-icon>
              {{ $t('uiAutomation.common.edit') }}
            </el-button>
            <el-button size="small" type="danger" :disabled="loading" @click="handleDeleteElement(row)">
              <el-icon><Delete /></el-icon>
              {{ $t('uiAutomation.common.delete') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      
      <div class="pagination-container">
        <el-pagination
          v-model:current-page="pagination.currentPage"
          v-model:page-size="pagination.pageSize"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          :total="total"
          @size-change="handleSizeChange"
          @current-change="handleCurrentChange"
        />
      </div>
    </div>
    
    <!-- 创建元素对话框 -->
    <el-dialog v-model="showCreateDialog" :title="$t('uiAutomation.element.createElement')" width="600px" :close-on-click-modal="false">
      <el-form ref="createFormRef" :model="createForm" :rules="formRules" label-width="100px">
        <el-form-item :label="$t('uiAutomation.element.elementName')" prop="name">
          <el-input v-model="createForm.name" :placeholder="$t('uiAutomation.element.rules.nameRequired')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.page')" prop="page">
          <el-input v-model="createForm.page" :placeholder="$t('uiAutomation.element.rules.pageRequired')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.common.description')" prop="description">
          <el-input v-model="createForm.description" type="textarea" :placeholder="$t('uiAutomation.common.description')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.locatorStrategy')" prop="strategy">
          <el-select v-model="createForm.strategy" :placeholder="$t('uiAutomation.element.rules.strategyRequired')" @change="onStrategyChange">
            <el-option v-for="strategy in strategies" :key="strategy.id" :label="strategy.name" :value="strategy.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.locatorValue')" prop="locator_value">
          <el-input v-model="createForm.locator_value" :placeholder="$t('uiAutomation.element.rules.locatorRequired')" />
          <div class="el-form-item__help">
            <small style="color: #606266;">
              {{ $t('uiAutomation.element.locatorTip.title') }}<br>
              - {{ $t('uiAutomation.element.locatorTip.id') }}<br>
              - {{ $t('uiAutomation.element.locatorTip.css') }}<br>
              - {{ $t('uiAutomation.element.locatorTip.xpath') }}<br>
              - {{ $t('uiAutomation.element.locatorTip.other') }}
            </small>
          </div>
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.isUnique')" prop="is_unique">
          <el-switch v-model="createForm.is_unique" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.waitTimeout')" prop="wait_timeout">
          <el-input-number v-model="createForm.wait_timeout" :min="0" :max="30" :step="1" />
        </el-form-item>
      </el-form>
      <template #footer>
        <span class="dialog-footer">
          <el-button @click="showCreateDialog = false">{{ $t('uiAutomation.common.cancel') }}</el-button>
          <el-button type="primary" @click="handleCreate">{{ $t('uiAutomation.common.confirm') }}</el-button>
        </span>
      </template>
    </el-dialog>
    
    <!-- 编辑元素对话框 -->
    <el-dialog v-model="showEditDialog" :title="$t('uiAutomation.element.editElement')" width="600px" :close-on-click-modal="false">
      <el-form ref="editFormRef" :model="editForm" :rules="formRules" label-width="100px">
        <el-form-item :label="$t('uiAutomation.element.elementName')" prop="name">
          <el-input v-model="editForm.name" :placeholder="$t('uiAutomation.element.rules.nameRequired')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.page')" prop="page">
          <el-input v-model="editForm.page" :placeholder="$t('uiAutomation.element.rules.pageRequired')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.common.description')" prop="description">
          <el-input v-model="editForm.description" type="textarea" :placeholder="$t('uiAutomation.common.description')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.locatorStrategy')" prop="strategy">
          <el-select v-model="editForm.strategy" :placeholder="$t('uiAutomation.element.rules.strategyRequired')" @change="onEditStrategyChange">
            <el-option v-for="strategy in strategies" :key="strategy.id" :label="strategy.name" :value="strategy.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.locatorValue')" prop="locator_value">
          <el-input v-model="editForm.locator_value" :placeholder="$t('uiAutomation.element.rules.locatorRequired')" />
          <div class="el-form-item__help">
            <small style="color: #606266;">
              {{ $t('uiAutomation.element.locatorTip.title') }}<br>
              - {{ $t('uiAutomation.element.locatorTip.id') }}<br>
              - {{ $t('uiAutomation.element.locatorTip.css') }}<br>
              - {{ $t('uiAutomation.element.locatorTip.xpath') }}<br>
              - {{ $t('uiAutomation.element.locatorTip.other') }}
            </small>
          </div>
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.isUnique')" prop="is_unique">
          <el-switch v-model="editForm.is_unique" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.element.waitTimeout')" prop="wait_timeout">
          <el-input-number v-model="editForm.wait_timeout" :min="0" :max="30" :step="1" />
        </el-form-item>
      </el-form>
      <template #footer>
        <span class="dialog-footer">
          <el-button @click="showEditDialog = false">{{ $t('uiAutomation.common.cancel') }}</el-button>
          <el-button type="primary" @click="handleEdit">{{ $t('uiAutomation.common.confirm') }}</el-button>
        </span>
      </template>
    </el-dialog>
    
    <!-- 元素详情对话框 -->
    <el-dialog v-model="showDetailDialog" :title="$t('uiAutomation.element.detailTitle')" width="600px">
      <div v-if="detailLoading" v-loading="detailLoading" style="height: 72px" />
      <el-alert v-else-if="detailError" type="error" :closable="false" show-icon :title="$t('uiAutomation.element.messages.loadDetailFailed')">
        <el-button link type="primary" @click="retryElementDetail">{{ $t('testcase.retry') }}</el-button>
      </el-alert>
      <el-descriptions v-else-if="currentElementDetail.id" v-loading="detailLoading" :column="1" border>
        <el-descriptions-item :label="$t('uiAutomation.element.elementName')">{{ currentElementDetail.name }}</el-descriptions-item>
        <el-descriptions-item :label="$t('uiAutomation.element.page')">{{ currentElementDetail.page }}</el-descriptions-item>
        <el-descriptions-item :label="$t('uiAutomation.common.description')">{{ currentElementDetail.description }}</el-descriptions-item>
        <el-descriptions-item :label="$t('uiAutomation.element.locatorStrategy')">{{ currentElementDetail.locator_strategy?.name || $t('uiAutomation.element.unknown') }}</el-descriptions-item>
        <el-descriptions-item :label="$t('uiAutomation.element.locatorValue')">{{ currentElementDetail.locator_value }}</el-descriptions-item>
      </el-descriptions>
      <el-empty v-else-if="!detailLoading" :description="$t('uiAutomation.element.messages.loadDetailFailed')" />
    </el-dialog>

    <!-- 定位器关联影响范围 -->
    <el-dialog v-model="showImpactDialog" :title="$t('uiAutomation.element.impact.title')" width="760px">
      <div v-loading="impactLoading" class="locator-impact">
        <el-alert v-if="impactError" type="error" :closable="false" show-icon :title="impactError">
          <el-button link type="primary" @click="retryLocatorImpact">{{ $t('testcase.retry') }}</el-button>
        </el-alert>
        <template v-if="locatorImpact">
          <el-alert type="info" :closable="false" show-icon :title="$t('uiAutomation.element.impact.scopeNotice')" />
          <el-descriptions :column="4" border style="margin: 16px 0">
            <el-descriptions-item :label="$t('uiAutomation.element.impact.pageObjects')">{{ locatorImpact.page_objects.length }}</el-descriptions-item>
            <el-descriptions-item :label="$t('uiAutomation.element.impact.scripts')">{{ locatorImpact.scripts.length }}</el-descriptions-item>
            <el-descriptions-item :label="$t('uiAutomation.element.impact.testCases')">{{ locatorImpact.test_cases.length }}</el-descriptions-item>
            <el-descriptions-item :label="$t('uiAutomation.element.impact.testSuites')">{{ locatorImpact.test_suites.length }}</el-descriptions-item>
          </el-descriptions>
          <el-collapse>
            <el-collapse-item :title="$t('uiAutomation.element.impact.pageObjects')" name="pageObjects">
              <el-empty v-if="!locatorImpact.page_objects.length" :description="$t('uiAutomation.common.noData')" />
              <div v-for="item in locatorImpact.page_objects" :key="item.id" class="impact-row">
                <strong>{{ item.name }}</strong>
                <el-tag v-for="method in item.method_names" :key="method" size="small">{{ method }}</el-tag>
              </div>
            </el-collapse-item>
            <el-collapse-item :title="$t('uiAutomation.element.impact.scripts')" name="scripts">
              <el-empty v-if="!locatorImpact.scripts.length" :description="$t('uiAutomation.common.noData')" />
              <div v-for="item in locatorImpact.scripts" :key="item.id" class="impact-row">
                <strong>{{ item.name }}</strong>
                <el-tag v-for="reference in item.references" :key="reference" size="small" type="info">{{ impactReferenceLabel(reference) }}</el-tag>
              </div>
            </el-collapse-item>
            <el-collapse-item :title="$t('uiAutomation.element.impact.testCases')" name="testCases">
              <el-empty v-if="!locatorImpact.test_cases.length" :description="$t('uiAutomation.common.noData')" />
              <div v-for="item in locatorImpact.test_cases" :key="item.id" class="impact-row">
                <strong>{{ item.name }}</strong>
                <span>{{ $t('uiAutomation.element.impact.steps', { steps: item.step_numbers.join(', ') }) }}</span>
              </div>
            </el-collapse-item>
            <el-collapse-item :title="$t('uiAutomation.element.impact.testSuites')" name="testSuites">
              <el-empty v-if="!locatorImpact.test_suites.length" :description="$t('uiAutomation.common.noData')" />
              <div v-for="item in locatorImpact.test_suites" :key="item.id" class="impact-row">
                <strong>{{ item.name }}</strong>
                <el-tag v-for="reference in item.references" :key="reference" size="small" type="info">{{ impactReferenceLabel(reference) }}</el-tag>
              </div>
            </el-collapse-item>
          </el-collapse>
          <el-alert class="impact-blind-spots" type="warning" :closable="false" :title="$t('uiAutomation.element.impact.blindSpots')">
            <ul><li v-for="blindSpot in locatorImpact.coverage.blind_spots" :key="blindSpot">{{ impactBlindSpotText(blindSpot) }}</li></ul>
          </el-alert>
        </template>
      </div>
      <template #footer>
        <el-button @click="showImpactDialog = false">{{ $t('uiAutomation.common.close') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Search, View, Edit, Delete } from '@element-plus/icons-vue'
import {
  getUiProjects,
  getElements,
  createElement,
  updateElement,
  deleteElement,
  getElementDetail,
  getElementImpact,
  getLocatorStrategies
} from '@/api/ui_automation'
import { loadUiProjectOptions } from '@/utils/ui-project-context.mjs'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()

// 项目和元素数据
const projects = ref([])
const projectsLoadError = ref(false)
const projectId = ref('')
const elements = ref([])
const elementsLoadError = ref(false)
let elementsRequestId = 0
let detailRequestId = 0
let impactRequestId = 0
let currentEditProjectId = null
const belongsToSelectedProject = element => {
  if (!projectId.value || !element) return false
  const rowProject = element?.project?.id ?? element?.project_id ?? element?.project
  return rowProject == null || String(rowProject) === String(projectId.value)
}
const isElementCurrent = element => belongsToSelectedProject(element)
  && elements.value.some(row => String(row.id) === String(element.id))

// 定位策略数据
const strategies = ref([])
const pages = ref([])
const loading = ref(false)
const total = ref(0)
const pagination = reactive({
  currentPage: 1,
  pageSize: 10
})

// 搜索和筛选
const searchText = ref('')
const strategyFilter = ref('')
const pageFilter = ref('')

// 表单相关
const showCreateDialog = ref(false)
const showEditDialog = ref(false)
const showDetailDialog = ref(false)
const createFormRef = ref(null)
const editFormRef = ref(null)
const currentEditId = ref(null)
const currentElementDetail = ref({})
const detailElementId = ref(null)
const detailLoading = ref(false)
const detailError = ref(false)
const showImpactDialog = ref(false)
const impactLoading = ref(false)
const impactError = ref(false)
const impactElement = ref(null)
const locatorImpact = ref(null)

// 表单数据
const createForm = reactive({
  project: '',
  name: '',
  page: '',
  description: '',
  strategy: '',
  locator_value: '',
  is_unique: false,
  wait_timeout: 5
})

const editForm = reactive({
  project: '',
  name: '',
  page: '',
  description: '',
  strategy: '',
  locator_value: '',
  is_unique: false,
  wait_timeout: 5
})

// 表单验证规则
const formRules = computed(() => ({
  name: [
    { required: true, message: t('uiAutomation.element.rules.nameRequired'), trigger: 'blur' },
    { min: 2, max: 100, message: t('uiAutomation.element.rules.nameLength'), trigger: 'blur' }
  ],
  page: [
    { required: true, message: t('uiAutomation.element.rules.pageRequired'), trigger: 'blur' }
  ],
  strategy: [
    { required: true, message: t('uiAutomation.element.rules.strategyRequired'), trigger: 'change' }
  ],
  locator_value: [
    { required: true, message: t('uiAutomation.element.rules.locatorRequired'), trigger: 'blur' }
  ]
}))

// 格式化日期
const formatDate = (row, column, cellValue) => {
  if (!cellValue) return ''
  return new Date(cellValue).toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  })
}

watch(showDetailDialog, visible => {
  if (!visible) {
    detailRequestId += 1
    detailLoading.value = false
  }
}, { flush: 'sync' })
watch(showImpactDialog, visible => {
  if (!visible) impactRequestId += 1
}, { flush: 'sync' })

// 加载项目列表
const loadProjects = async () => {
  try {
    projects.value = await loadUiProjectOptions(getUiProjects)
    projectsLoadError.value = false
  } catch (error) {
    projectsLoadError.value = true
    ElMessage.error(t('uiAutomation.project.messages.loadFailed'))
    console.error('获取项目列表失败:', error)
  }
}

// 加载定位策略
const loadStrategies = async () => {
  try {
    const response = await getLocatorStrategies()
    strategies.value = response.data.results || response.data
  } catch (error) {
    ElMessage.error(t('uiAutomation.element.messages.loadStrategiesFailed'))
    console.error('获取定位策略失败:', error)
  }
}

// 处理显示创建对话框
const handleShowCreateDialog = () => {
  if (projectId.value && !loading.value) showCreateDialog.value = true
}

// 加载元素列表
const loadElements = async () => {
  const requestId = ++elementsRequestId
  detailRequestId += 1
  impactRequestId += 1
  showDetailDialog.value = false
  showImpactDialog.value = false
  detailElementId.value = null
  currentElementDetail.value = {}
  detailError.value = false
  detailLoading.value = false
  impactElement.value = null
  locatorImpact.value = null
  impactError.value = false
  impactLoading.value = false
  showEditDialog.value = false
  currentEditId.value = null
  currentEditProjectId = null
  const context = {
    project: projectId.value,
    page: pagination.currentPage,
    pageSize: pagination.pageSize,
    search: searchText.value,
    strategy: strategyFilter.value,
    pageFilter: pageFilter.value,
  }
  const isCurrent = () => requestId === elementsRequestId
    && String(projectId.value) === String(context.project)
    && pagination.currentPage === context.page
    && pagination.pageSize === context.pageSize
    && searchText.value === context.search
    && String(strategyFilter.value) === String(context.strategy)
    && pageFilter.value === context.pageFilter

  elements.value = []
  pages.value = []
  // Keep the pager stable during a page fetch. Zeroing total would force page 1.
  if (!context.project || context.page === 1) total.value = 0
  elementsLoadError.value = false
  if (!context.project) {
    loading.value = false
    return
  }

  loading.value = true
  try {
    const params = { project: context.project, page: context.page, page_size: context.pageSize }
    if (context.search) params.search = context.search
    if (context.strategy) params.locator_strategy = context.strategy
    if (context.pageFilter) params.page_name = context.pageFilter

    const response = await getElements(params)
    if (!isCurrent()) return
    const body = response.data || {}
    const rows = Array.isArray(body.results) ? body.results : (Array.isArray(body) ? body : [])
    elements.value = rows
    total.value = Number(body.count ?? rows.length)
    pages.value = [...new Set(rows.map(element => element.page).filter(Boolean))]
  } catch (error) {
    if (!isCurrent()) return
    elementsLoadError.value = true
    ElMessage.error(t('uiAutomation.element.messages.loadFailed'))
    console.error('获取元素列表失败:', error)
  } finally {
    if (requestId === elementsRequestId) loading.value = false
  }
}

// 项目变更处理
const onProjectChange = () => {
  elementsRequestId += 1
  detailRequestId += 1
  impactRequestId += 1
  elements.value = []
  pages.value = []
  total.value = 0
  elementsLoadError.value = false
  currentElementDetail.value = {}
  detailElementId.value = null
  detailError.value = false
  detailLoading.value = false
  locatorImpact.value = null
  impactElement.value = null
  impactError.value = false
  impactLoading.value = false
  showDetailDialog.value = false
  showImpactDialog.value = false
  showEditDialog.value = false
  currentEditProjectId = null
  searchText.value = ''
  strategyFilter.value = ''
  pageFilter.value = ''
  pagination.currentPage = 1
  createForm.project = projectId.value
  return loadElements()
}

// 搜索处理
const handleSearch = () => {
  pagination.currentPage = 1
  loadElements()
}

// 筛选处理
const handleFilter = () => {
  pagination.currentPage = 1
  loadElements()
}

// 分页处理
const handleSizeChange = (size) => {
  pagination.pageSize = size
  loadElements()
}

const handleCurrentChange = (current) => {
  pagination.currentPage = current
  loadElements()
}

const showElementDetail = async element => {
  const id = typeof element === 'object' ? element?.id : element
  const currentElement = elements.value.find(item => String(item.id) === String(id))
  if (!id || !isElementCurrent(currentElement) || (typeof element === 'object' && !belongsToSelectedProject(element))) return
  const requestId = ++detailRequestId
  detailElementId.value = id
  const project = projectId.value
  const listRequestId = elementsRequestId
  const isCurrent = () => requestId === detailRequestId && listRequestId === elementsRequestId && String(projectId.value) === String(project)
  currentElementDetail.value = {}
  detailError.value = false
  detailLoading.value = true
  showDetailDialog.value = true
  try {
    const response = await getElementDetail(id)
    if (!isCurrent()) return
    const detailProject = response.data?.project?.id ?? response.data?.project_id ?? response.data?.project
    if (detailProject != null && String(detailProject) !== String(project)) {
      detailError.value = true
      return
    }
    currentElementDetail.value = response.data
    showDetailDialog.value = true
  } catch (error) {
    if (!isCurrent()) return
    detailError.value = true
    ElMessage.error(t('uiAutomation.element.messages.loadDetailFailed'))
    console.error('获取元素详情失败:', error)
  } finally {
    if (isCurrent()) detailLoading.value = false
  }
}

const retryElementDetail = () => detailElementId.value != null && showElementDetail(detailElementId.value)

const showLocatorImpact = async element => {
  if (!isElementCurrent(element)) return
  const snapshot = { ...element }
  const project = projectId.value
  const listRequestId = elementsRequestId
  const requestId = ++impactRequestId
  impactElement.value = snapshot
  locatorImpact.value = null
  impactError.value = false
  showImpactDialog.value = true
  impactLoading.value = true
  const isCurrent = () => requestId === impactRequestId
    && showImpactDialog.value
    && listRequestId === elementsRequestId
    && String(projectId.value) === String(project)
    && String(impactElement.value?.id) === String(snapshot.id)
  try {
    const response = await getElementImpact(snapshot.id)
    if (!isCurrent()) return
    const impactProject = response.data?.project_id ?? response.data?.project?.id ?? response.data?.project
    if (impactProject != null && String(impactProject) !== String(project)) return
    locatorImpact.value = response.data
  } catch (error) {
    if (!isCurrent()) return
    impactError.value = true
    ElMessage.error(t('uiAutomation.element.impact.loadFailed'))
    console.error('获取定位器影响范围失败:', error)
  } finally {
    if (isCurrent()) impactLoading.value = false
  }
}

const retryLocatorImpact = () => impactElement.value && showLocatorImpact(impactElement.value)

const impactReferenceLabel = (reference) => {
  const labels = {
    page_object_step: t('uiAutomation.element.impact.references.pageObjectStep'),
    script_step_element: t('uiAutomation.element.impact.references.scriptStepElement'),
    script_element_usage: t('uiAutomation.element.impact.references.scriptElementUsage'),
    suite_script: t('uiAutomation.element.impact.references.suiteScript'),
    suite_case: t('uiAutomation.element.impact.references.suiteCase')
  }
  return labels[reference] || reference
}

const impactBlindSpotText = (blindSpot) => {
  const labels = {
    inline_code_locator: t('uiAutomation.element.impact.blindSpotDetails.inlineCodeLocator'),
    freeform_params_or_missing_usage: t('uiAutomation.element.impact.blindSpotDetails.freeformParamsOrMissingUsage'),
    saved_relations_only: t('uiAutomation.element.impact.blindSpotDetails.savedRelationsOnly')
  }
  return labels[blindSpot] || blindSpot
}

// 编辑元素
const editElement = element => {
  if (!isElementCurrent(element) || loading.value) return
  currentEditId.value = element.id
  currentEditProjectId = projectId.value

  // 查找策略ID - 修正字段名
  const strategy = strategies.value.find(s => s.name === element.locator_strategy?.name)

  // 复制元素数据到编辑表单
  Object.assign(editForm, {
    project: element.project,
    name: element.name,
    page: element.page,
    description: element.description,
    strategy: strategy ? strategy.id : '',
    locator_value: element.locator_value,
    is_unique: element.is_unique,
    wait_timeout: element.wait_timeout || 5
  })

  showEditDialog.value = true
}

const handleDeleteElement = async element => {
  const currentElement = typeof element === 'object'
    ? element
    : elements.value.find(item => String(item.id) === String(element))
  if (loading.value || !isElementCurrent(currentElement)) return
  const project = projectId.value
  const listRequestId = elementsRequestId
  try {
    await ElMessageBox.confirm(t('uiAutomation.element.messages.deleteConfirm'), t('uiAutomation.messages.confirm.delete'), {
      confirmButtonText: t('uiAutomation.common.confirm'),
      cancelButtonText: t('uiAutomation.common.cancel'),
      type: 'warning'
    })
    if (String(projectId.value) !== String(project) || listRequestId !== elementsRequestId || !isElementCurrent(currentElement)) return

    await deleteElement(currentElement.id)
    if (String(projectId.value) !== String(project) || listRequestId !== elementsRequestId) return
    ElMessage.success(t('uiAutomation.element.messages.deleteSuccess'))
    await loadElements()
  } catch (error) {
    if (error === 'cancel' || error === 'close' || String(projectId.value) !== String(project)) return
    ElMessage.error(t('uiAutomation.element.messages.deleteFailed'))
    console.error('删除元素失败:', error)
  }
}

// 定位策略变更处理
const onStrategyChange = () => {
  // 可以根据定位策略类型提供不同的输入提示或验证
}

const onEditStrategyChange = () => {
  // 可以根据定位策略类型提供不同的输入提示或验证
}

const handleCreate = async () => {
  const project = projectId.value
  if (!project || !createFormRef.value) return
  const validate = await createFormRef.value.validate()
  if (!validate || String(projectId.value) !== String(project)) return

  const apiFormData = {
    name: createForm.name,
    page: createForm.page,
    description: createForm.description,
    locator_value: createForm.locator_value,
    project_id: project,
    locator_strategy_id: createForm.strategy,
    is_unique: createForm.is_unique,
    wait_timeout: createForm.wait_timeout
  }
  try {
    await createElement(apiFormData)
    if (String(projectId.value) !== String(project)) return
    ElMessage.success(t('uiAutomation.element.messages.createSuccess'))
    showCreateDialog.value = false
    Object.assign(createForm, {
      name: '', page: '', description: '', strategy: '', locator_value: '', is_unique: false, wait_timeout: 5
    })
    await loadElements()
  } catch (error) {
    if (String(projectId.value) !== String(project)) return
    console.error('创建元素失败:', error)
    if (error.response && error.response.data) {
      const errorData = error.response.data
      if (errorData.locator_strategy_id) {
        ElMessage.error(errorData.locator_strategy_id[0])
      } else if (errorData.project_id) {
        ElMessage.error(errorData.project_id[0])
      } else {
        ElMessage.error(t('uiAutomation.element.messages.createFailed') + ': ' + JSON.stringify(errorData))
      }
    } else {
      ElMessage.error(t('uiAutomation.element.messages.createFailed'))
    }
  }
}

// 处理编辑元素
const handleEdit = async () => {
  const id = currentEditId.value
  const project = currentEditProjectId
  const currentElement = elements.value.find(item => String(item.id) === String(id))
  if (id == null || !isElementCurrent(currentElement) || String(projectId.value) !== String(project) || !editFormRef.value) return
  const validate = await editFormRef.value.validate()
  if (!validate || String(projectId.value) !== String(project) || String(currentEditId.value) !== String(id)
    || !isElementCurrent(elements.value.find(item => String(item.id) === String(id)))) return

  const apiFormData = {
    name: editForm.name,
    page: editForm.page,
    description: editForm.description,
    locator_value: editForm.locator_value,
    project_id: project,
    locator_strategy_id: editForm.strategy,
    is_unique: editForm.is_unique,
    wait_timeout: editForm.wait_timeout
  }
  try {
    await updateElement(id, apiFormData)
    if (String(projectId.value) !== String(project) || String(currentEditId.value) !== String(id)) return
    ElMessage.success(t('uiAutomation.element.messages.updateSuccess'))
    showEditDialog.value = false
    await loadElements()
  } catch (error) {
    if (String(projectId.value) === String(project) && String(currentEditId.value) === String(id)) {
      ElMessage.error(t('uiAutomation.element.messages.updateFailed'))
      console.error('更新元素失败:', error)
    }
  }
}

// 监听项目选择变化
watch(projectId, (newValue) => {
  if (newValue) {
    createForm.project = newValue
  }
})

// 组件挂载时加载数据
onMounted(async () => {
  await Promise.all([
    loadProjects(),
    loadStrategies()
  ])

  // 如果有项目，默认选择第一个
  if (projects.value.length > 0) {
    projectId.value = projects.value[0].id
    createForm.project = projectId.value
    await loadElements()
  }
})
</script>

<style scoped>
.page-container {
  padding: 20px;
  height: 100%;
  overflow-y: auto;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}

.page-title {
  margin: 0;
  font-size: 24px;
}

.card-container {
  background-color: #fff;
  border-radius: 8px;
  padding: 20px;
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
}

.filter-bar {
  margin-bottom: 20px;
}

.pagination-container {
  margin-top: 20px;
  display: flex;
  justify-content: flex-end;
}
</style>