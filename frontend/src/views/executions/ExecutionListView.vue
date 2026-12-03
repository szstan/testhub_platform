<template>
  <div class="execution-list">
    <div class="header">
      <h1>{{ $t('execution.testPlan') }}</h1>
      <div class="header-actions">
        <el-button
          v-if="selectedPlans.length > 0"
          type="danger"
          :icon="Delete"
          @click="batchDeletePlans"
          :disabled="isDeleting">
          {{ $t('execution.batchDelete') }} ({{ selectedPlans.length }})
        </el-button>
        <el-button v-if="writableProjects.length" type="primary" @click="openCreatePlanDialog">
          <el-icon><Plus /></el-icon>
          {{ $t('execution.newPlan') }}
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="suitePrefillName"
      class="suite-prefill-notice"
      type="info"
      :closable="false"
      :title="message('execution.planFromSuiteTitle', { name: suitePrefillName }, 'Cases from {name} added to this plan')"
      :description="message('execution.planFromSuiteOrderNote', null, 'Suite membership is reused by case ID; execution order is not carried into the plan.')"
    />

    <div class="filter-bar">
      <el-form :inline="true">
        <el-form-item :label="$t('execution.project')">
          <el-select v-model="filters.project" :placeholder="$t('execution.selectProject')" clearable style="width: 200px">
            <el-option v-for="item in projects" :key="item.id" :label="item.name" :value="item.id"></el-option>
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.status')">
          <el-select v-model="filters.is_active" :placeholder="$t('execution.selectStatus')" clearable style="width: 120px">
            <el-option :label="$t('execution.filterActive')" :value="true"></el-option>
            <el-option :label="$t('execution.filterClosed')" :value="false"></el-option>
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="applyFilters">{{ $t('common.search') }}</el-button>
          <el-button @click="resetFilters">{{ $t('common.reset') }}</el-button>
        </el-form-item>
      </el-form>
    </div>

    <el-table
      :data="testPlans"
      style="width: 100%"
      v-loading="loading"
      @selection-change="handleSelectionChange">
      <el-table-column type="selection" width="55" :selectable="canWritePlan" />
      <el-table-column
        type="index"
        :label="$t('execution.serialNumber')"
        width="80"
        :index="getSerialNumber" />
      <el-table-column prop="name" :label="$t('execution.planName')" min-width="200">
        <template #default="scope">
          <el-link type="primary" @click="viewPlan(scope.row.id)">
            {{ scope.row.name }}
          </el-link>
        </template>
      </el-table-column>
      <el-table-column prop="projects" :label="$t('execution.projects')" width="200">
        <template #default="scope">
          <span v-if="scope.row.projects && scope.row.projects.length > 0">
            {{ scope.row.projects.join(', ') }}
          </span>
          <span v-else>{{ $t('execution.noData') }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="version" :label="$t('execution.version')" width="120"></el-table-column>
      <el-table-column prop="creator.username" :label="$t('execution.creator')" width="120"></el-table-column>
      <el-table-column :label="$t('execution.status')" width="100">
        <template #default="scope">
          <el-tag :type="scope.row.is_active ? 'success' : 'info'">
            {{ scope.row.is_active ? $t('execution.active') : $t('execution.closed') }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="created_at" :label="$t('execution.createdAt')" width="180">
        <template #default="scope">
          {{ formatDate(scope.row.created_at) }}
        </template>
      </el-table-column>
      <el-table-column :label="$t('execution.actions')" width="220" fixed="right" class-name="action-col">
        <template #default="scope">
          <el-button size="small" type="primary" @click="viewPlan(scope.row.id)">
            {{ $t('execution.viewExecution') }}
          </el-button>
          <el-tag v-if="!canWritePlan(scope.row)" size="small" type="info">{{ $t('execution.planReadOnly') }}</el-tag>
          <el-button v-if="canWritePlan(scope.row)" size="small" type="warning" @click="editPlan(scope.row)">
            {{ $t('common.edit') }}
          </el-button>
          <el-button
            v-if="canWritePlan(scope.row)"
            size="small"
            :type="scope.row.is_active ? 'danger' : 'success'"
            @click="togglePlanStatus(scope.row)">
            {{ scope.row.is_active ? $t('execution.closePlan') : $t('execution.activatePlan') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="pagination">
      <el-pagination
        v-model:current-page="currentPage"
        v-model:page-size="pageSize"
        :page-sizes="[10, 20, 50, 100]"
        :small="false"
        :total="total"
        layout="total, sizes, prev, pager, next, jumper"
        @size-change="handleSizeChange"
        @current-change="handleCurrentChange"
      />
    </div>

    <!-- 创建测试计划对话框 -->
    <el-dialog :title="$t('execution.createPlanDialog')" v-model="isCreatePlanDialogOpen" width="600px" :close-on-click-modal="false">
      <el-form :model="newPlanForm" :rules="newPlanRules" ref="planFormRef" label-width="100px">
        <el-form-item :label="$t('execution.planName')" prop="name">
          <el-input v-model="newPlanForm.name" :placeholder="$t('execution.planNamePlaceholder')"></el-input>
        </el-form-item>
        <el-form-item :label="$t('execution.planDescription')">
          <el-input
            v-model="newPlanForm.description"
            type="textarea"
            :rows="3"
            :placeholder="$t('execution.planDescriptionPlaceholder')">
          </el-input>
        </el-form-item>
        <el-form-item :label="$t('execution.relatedProjects')" prop="projects" :error="newPlanFieldErrors.projects">
          <el-select
            v-model="newPlanForm.projects"
            multiple
            :placeholder="$t('execution.selectProjects')"
            style="width: 100%"
            @change="handleProjectChange('create', $event)">
            <el-option v-for="item in writableProjects" :key="item.id" :label="item.name" :value="item.id"></el-option>
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.relatedVersion')" prop="version" :error="newPlanFieldErrors.version">
          <el-select
            v-model="newPlanForm.version"
            :placeholder="$t('execution.selectVersion')"
            :disabled="newPlanForm.projects.length === 0"
            style="width: 100%"
            @change="clearPlanFieldError('create', 'version')">
            <el-option v-for="item in createPlanVersions" :key="item.id" :label="item.name" :value="item.id"></el-option>
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.testCases')" prop="testcases">
          <div class="testcase-picker-trigger">
            <el-button
              type="primary"
              plain
              :disabled="!newPlanForm.projects || newPlanForm.projects.length === 0"
              @click="openTestcaseSelector('create')"
            >
              {{ $t('execution.selectTestcasesButton') }}
            </el-button>
            <span class="testcase-selection-tip">
              {{
                newPlanForm.testcases.length > 0
                  ? $t('execution.selectedTestcasesCount', { count: newPlanForm.testcases.length })
                  : $t('execution.noTestcasesSelected')
              }}
            </span>
            <el-button
              v-if="newPlanForm.testcases.length > 0"
              link
              type="primary"
              @click="openTestcaseSelector('create')"
            >
              {{ $t('execution.modifyTestcasesSelection') }}
            </el-button>
          </div>
        </el-form-item>
        <el-form-item :label="$t('execution.assignees')">
          <el-select v-model="newPlanForm.assignees" multiple :placeholder="$t('execution.selectAssignees')" style="width: 100%" @change="handleAssigneeSelectionChange">
            <el-option v-for="item in users" :key="item.id" :label="item.username" :value="item.id"></el-option>
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <span class="dialog-footer">
          <el-button @click="isCreatePlanDialogOpen = false">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" @click="createPlan" :loading="creating">{{ $t('execution.createPlan') }}</el-button>
        </span>
      </template>
    </el-dialog>

    <!-- 编辑测试计划对话框 -->
    <el-dialog :title="$t('execution.editPlanDialog')" v-model="isEditPlanDialogOpen" width="600px" :close-on-click-modal="false">
      <el-form :model="editPlanForm" :rules="editPlanRules" ref="editPlanFormRef" label-width="100px">
        <el-form-item :label="$t('execution.planName')" prop="name">
          <el-input v-model="editPlanForm.name" :placeholder="$t('execution.planNamePlaceholder')"></el-input>
        </el-form-item>
        <el-form-item :label="$t('execution.planDescription')">
          <el-input
            v-model="editPlanForm.description"
            type="textarea"
            :rows="3"
            :placeholder="$t('execution.planDescriptionPlaceholder')">
          </el-input>
        </el-form-item>
        <el-form-item :label="$t('execution.relatedProjects')" prop="projects" :error="editPlanFieldErrors.projects">
          <el-select
            v-model="editPlanForm.projects"
            multiple
            :placeholder="$t('execution.selectProjects')"
            style="width: 100%"
            @change="handleProjectChange('edit', $event)">
            <el-option v-for="item in writableProjects" :key="item.id" :label="item.name" :value="item.id"></el-option>
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.relatedVersion')" prop="version" :error="editPlanFieldErrors.version">
          <el-select
            v-model="editPlanForm.version"
            :placeholder="$t('execution.selectVersion')"
            :disabled="editPlanForm.projects.length === 0"
            style="width: 100%"
            @change="clearPlanFieldError('edit', 'version')">
            <el-option v-for="item in editPlanVersions" :key="item.id" :label="item.name" :value="item.id"></el-option>
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.testCases')" prop="testcases">
          <div class="testcase-picker-trigger">
            <el-button
              type="primary"
              plain
              :disabled="!editPlanForm.projects || editPlanForm.projects.length === 0"
              @click="openTestcaseSelector('edit')"
            >
              {{ $t('execution.selectTestcasesButton') }}
            </el-button>
            <span class="testcase-selection-tip">
              {{
                editPlanForm.testcases.length > 0
                  ? $t('execution.selectedTestcasesCount', { count: editPlanForm.testcases.length })
                  : $t('execution.noTestcasesSelected')
              }}
            </span>
            <el-button
              v-if="editPlanForm.testcases.length > 0"
              link
              type="primary"
              @click="openTestcaseSelector('edit')"
            >
              {{ $t('execution.modifyTestcasesSelection') }}
            </el-button>
          </div>
        </el-form-item>
        <el-form-item :label="$t('execution.assignees')">
          <el-select v-model="editPlanForm.assignees" multiple :placeholder="$t('execution.selectAssignees')" style="width: 100%" @change="handleAssigneeSelectionChange">
            <el-option v-for="item in users" :key="item.id" :label="item.username" :value="item.id"></el-option>
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('execution.planStatus')">
          <el-switch
            v-model="editPlanForm.is_active"
            :active-text="$t('execution.activeText')"
            :inactive-text="$t('execution.inactiveText')">
          </el-switch>
        </el-form-item>
      </el-form>
      <template #footer>
        <span class="dialog-footer">
          <el-button @click="isEditPlanDialogOpen = false">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" @click="updatePlan" :loading="updating">{{ $t('execution.updatePlan') }}</el-button>
        </span>
      </template>
    </el-dialog>

    <el-dialog
      v-model="testcaseSelectorVisible"
      :title="$t('execution.testcaseSelectorTitle')"
      width="1100px"
      :close-on-click-modal="false"
    >
      <div class="testcase-selector-container">
        <div class="testcase-search-bar">
          <el-form :inline="true">
            <el-form-item :label="$t('execution.testcaseKeyword')">
              <el-input
                v-model="testcaseSelectorFilters.keyword"
                :placeholder="$t('execution.testcaseKeywordPlaceholder')"
                clearable
                style="width: 220px"
              />
            </el-form-item>
            <el-form-item :label="$t('execution.testcasePriority')">
              <el-select v-model="testcaseSelectorFilters.priority" clearable style="width: 160px">
                <el-option :label="$t('execution.allPriorities')" value="" />
                <el-option :label="$t('testcase.low')" value="low" />
                <el-option :label="$t('testcase.medium')" value="medium" />
                <el-option :label="$t('testcase.high')" value="high" />
                <el-option :label="$t('testcase.critical')" value="critical" />
              </el-select>
            </el-form-item>
            <el-form-item :label="$t('execution.testcaseType')">
              <el-select v-model="testcaseSelectorFilters.test_type" clearable style="width: 180px">
                <el-option :label="$t('execution.allTypes')" value="" />
                <el-option :label="$t('testcase.functional')" value="functional" />
                <el-option :label="$t('testcase.integration')" value="integration" />
                <el-option :label="$t('testcase.api')" value="api" />
                <el-option :label="$t('testcase.ui')" value="ui" />
                <el-option :label="$t('testcase.performance')" value="performance" />
                <el-option :label="$t('testcase.security')" value="security" />
              </el-select>
            </el-form-item>
            <el-form-item>
              <el-button type="primary">{{ $t('common.search') }}</el-button>
              <el-button @click="resetTestcaseSelectorFilters">{{ $t('execution.resetSearch') }}</el-button>
            </el-form-item>
          </el-form>
        </div>

        <el-table
          ref="testcaseSelectorTableRef"
          :data="testcaseSelectorList"
          v-loading="loadingTestcases"
          @selection-change="handleTestcaseSelectorSelectionChange"
          row-key="id"
          max-height="420"
        >
          <el-table-column type="selection" width="55" :reserve-selection="true" />
          <el-table-column :label="$t('execution.testcaseCode')" width="90">
            <template #default="{ row }">
              {{ row.id }}
            </template>
          </el-table-column>
          <el-table-column prop="title" :label="$t('execution.testcaseTitle')" min-width="420" show-overflow-tooltip />
          <el-table-column prop="priority" :label="$t('execution.testcasePriority')" width="120">
            <template #default="{ row }">
              <el-tag :class="`priority-tag ${row.priority}`">{{ getTestcasePriorityText(row.priority) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="test_type" :label="$t('execution.testcaseType')" width="140">
            <template #default="{ row }">
              {{ getTestcaseTypeText(row.test_type) }}
            </template>
          </el-table-column>
          <el-table-column prop="project__name" :label="$t('execution.testcaseProject')" width="180" show-overflow-tooltip />
        </el-table>
      </div>
      <template #footer>
        <span class="dialog-footer">
          <el-button @click="testcaseSelectorVisible = false">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" @click="confirmTestcaseSelection">
            {{ $t('execution.confirmSelectTestcases', { count: testcaseTempSelectedIds.length }) }}
          </el-button>
        </span>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, onBeforeUnmount, watch, computed, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Delete } from '@element-plus/icons-vue'
import api from '@/utils/api'
import { buildPlanRules } from '@/utils/execution-workflows.mjs'
import { createPlanEditRequestGate, filterVersionsForProjects, retainCoveredVersion, selectSuiteCaseIds } from './plan-form.mjs'

const { t } = useI18n()

const router = useRouter()
const loading = ref(false)
const creating = ref(false)
const updating = ref(false)
const testPlans = ref([])
const projects = ref([])
const writableProjects = computed(() => projects.value.filter(project => project.can_write === true))
const canWritePlan = (plan) => Array.isArray(plan?.project_ids) && plan.project_ids.length > 0 &&
  plan.project_ids.every(id => writableProjects.value.some(project => String(project.id) === String(id)))
const versions = ref([])
const testcases = ref([])
const filteredTestcases = ref([])
const loadingTestcases = ref(false)
const users = ref([])
const eligibleAssigneesRequestSequence = ref(0)
const assigneeSelectionSequence = ref(0)
const selectedPlans = ref([])
const isDeleting = ref(false)
const testcaseSelectorVisible = ref(false)
const testcaseSelectorMode = ref('create')
const testcaseSelectorTableRef = ref()
const testcaseTempSelectedIds = ref([])
const isSyncingTestcaseSelectorSelection = ref(false)
const testcaseSelectorFilters = reactive({
  keyword: '',
  priority: '',
  test_type: ''
})
let testcaseRequestSequence = 0
let createPlanFlow = 0
let editPlanSaveGeneration = 0
let disposed = false

// 分页
const currentPage = ref(1)
const pageSize = ref(20)
const total = ref(0)

// 筛选
const filters = reactive({
  project: null,
  is_active: null
})

// 表单
const isCreatePlanDialogOpen = ref(false)
const isEditPlanDialogOpen = ref(false)
const planFormRef = ref()
const editPlanFormRef = ref()
const newPlanFieldErrors = ref({})
const editPlanFieldErrors = ref({})
const suitePrefillName = ref('')
const newPlanForm = reactive({
  name: '',
  description: '',
  projects: [], // 改为数组
  version: null,
  testcases: [],
  assignees: []
})

const editPlanForm = reactive({
  id: null,
  name: '',
  description: '',
  projects: [],
  version: null,
  testcases: [],
  assignees: [],
  is_active: true
})

const editPlanRequestGate = createPlanEditRequestGate()
const captureEditPlanContext = () => JSON.stringify({ form: editPlanForm, dialogOpen: isEditPlanDialogOpen.value })

const newPlanRules = computed(() => buildPlanRules(newPlanForm, t))
const editPlanRules = computed(() => buildPlanRules(editPlanForm, t))
const createPlanVersions = computed(() => filterVersionsForProjects(versions.value, newPlanForm.projects))
const editPlanVersions = computed(() => filterVersionsForProjects(versions.value, editPlanForm.projects))

const fetchTestPlans = async () => {
  loading.value = true
  try {
    const params = {
      page: currentPage.value,
      page_size: pageSize.value,
      ...filters
    }
    // 过滤掉空值
    Object.keys(params).forEach(key => {
      if (params[key] === null || params[key] === '') {
        delete params[key]
      }
    })

    const response = await api.get('/executions/plans/', { params })
    testPlans.value = response.data.results || response.data || []
    total.value = response.data.count || testPlans.value.length
  } catch (error) {
    ElMessage.error(t('execution.fetchListFailed'))
  } finally {
    loading.value = false
  }
}

const fetchAllPlanOptions = async (url) => {
  const rows = new Map()
  for (let page = 1; page <= 1000; page += 1) {
    const response = await api.get(url, { params: { page, page_size: 100 } })
    const data = response.data
    if (Array.isArray(data)) return data
    if (!data || !Array.isArray(data.results)) throw new Error('Invalid option list response')
    const previousSize = rows.size
    data.results.forEach(row => rows.set(row?.id ?? `${page}:${rows.size}`, row))
    const count = Number(data.count)
    const hasMore = Boolean(data.next) || (Number.isFinite(count) && rows.size < count)
    if (!hasMore) return [...rows.values()]
    if (!data.results.length || rows.size === previousSize) throw new Error('Option pagination did not advance')
  }
  throw new Error('Option pagination limit reached')
}

const fetchBasicData = async () => {
  try {
    const [projectRows, versionRows] = await Promise.all([
      fetchAllPlanOptions('/projects/'),
      fetchAllPlanOptions('/versions/')
    ])
    projects.value = projectRows.filter(item => item !== null && item !== undefined)
    versions.value = versionRows.filter(item => item !== null && item !== undefined)
  } catch (error) {
    console.error('获取基础数据失败:', error)
    ElMessage.error(t('execution.fetchListFailed'))
  }
}

const clearEligibleAssignees = () => {
  eligibleAssigneesRequestSequence.value += 1
  users.value = []
}

const loadEligibleAssignees = async (projectIds, targetForm = null) => {
  const requestSequence = ++eligibleAssigneesRequestSequence.value
  const selectionSequence = assigneeSelectionSequence.value
  const selectedAssignees = targetForm ? [...targetForm.assignees] : []
  const selectedProjectIds = [...new Set((projectIds || []).map(String))]
  if (!selectedProjectIds.length) {
    users.value = []
    if (targetForm && selectionSequence === assigneeSelectionSequence.value) targetForm.assignees = []
    return []
  }

  const params = new URLSearchParams()
  selectedProjectIds.forEach(id => params.append('project_ids', id))
  const response = await api.get(`/executions/plans/eligible-assignees/?${params.toString()}`)
  if (requestSequence !== eligibleAssigneesRequestSequence.value) return null
  const rows = Array.isArray(response.data) ? response.data : response.data?.results || []
  users.value = rows.filter(item => item !== null && item !== undefined)
  if (targetForm && selectionSequence === assigneeSelectionSequence.value) {
    const eligibleIds = new Set(users.value.map(user => String(user.id)))
    targetForm.assignees = selectedAssignees.filter(id => eligibleIds.has(String(id)))
  }
  return users.value
}

// 根据选中的项目加载测试用例
const loadTestcasesByProjects = async (projectIds) => {
  const requestSequence = ++testcaseRequestSequence
  if (!projectIds || projectIds.length === 0) {
    filteredTestcases.value = []
    loadingTestcases.value = false
    return
  }

  loadingTestcases.value = true

  try {
    const params = new URLSearchParams()
    projectIds.forEach(id => params.append('project_ids', id))

    const response = await api.get(`/executions/plans/testcases_by_projects/?${params.toString()}`)
    if (requestSequence !== testcaseRequestSequence) return
    filteredTestcases.value = response.data.results || []
  } catch (error) {
    if (requestSequence !== testcaseRequestSequence) return
    console.error('Load testcases error:', error)
    if (error.response?.status === 400) {
      ElMessage.warning(error.response.data.detail || t('execution.selectProjectFirst'))
    } else if (error.response?.status === 401) {
      ElMessage.error(t('auth.loginFailed'))
    } else {
      ElMessage.error(t('execution.fetchTestcasesFailed') + ': ' + (error.response?.data?.detail || error.message))
    }
    filteredTestcases.value = []
  } finally {
    if (requestSequence === testcaseRequestSequence) loadingTestcases.value = false
  }
}

const clearPlanFieldError = (mode, field) => {
  const errors = mode === 'edit' ? editPlanFieldErrors : newPlanFieldErrors
  if (errors.value[field]) {
    const next = { ...errors.value }
    delete next[field]
    errors.value = next
  }
}

const clearPlanValidation = (mode, fields) => {
  const formRef = mode === 'edit' ? editPlanFormRef : planFormRef
  const errors = mode === 'edit' ? editPlanFieldErrors : newPlanFieldErrors
  errors.value = { ...errors.value, ...Object.fromEntries(fields.map(field => [field, ''])) }
  fields.forEach(field => clearPlanFieldError(mode, field))
  formRef.value?.clearValidate(fields)
}

const handleProjectChange = (mode, selectedProjects) => {
  const form = mode === 'edit' ? editPlanForm : newPlanForm
  form.testcases = []
  form.version = retainCoveredVersion(form.version, versions.value, selectedProjects)
  clearPlanValidation(mode, ['projects', 'version', 'testcases'])
  const assigneeOptions = loadEligibleAssignees(selectedProjects, form).catch(error => {
    console.error('Load eligible assignees error:', error)
    ElMessage.error(error.response?.data?.detail || t('execution.fetchListFailed'))
    return []
  })
  return Promise.all([loadTestcasesByProjects(selectedProjects), assigneeOptions])
}

const handleAssigneeSelectionChange = () => {
  assigneeSelectionSequence.value += 1
}

const setPlanFieldErrors = (target, error) => {
  const data = error.response?.data || {}
  const fields = ['name', 'description', 'projects', 'version', 'testcases', 'assignees']
  target.value = Object.fromEntries(fields
    .filter(field => data[field] !== undefined)
    .map(field => [field, Array.isArray(data[field]) ? data[field].join(' ') : String(data[field])]))
}

const message = (key, values, fallback) => {
  const translated = t(key, values)
  return translated !== key ? translated : fallback.replace(/\{(\w+)\}/g, (_match, name) => String(values?.[name] ?? `{${name}}`))
}

const testcaseSelectorList = computed(() => {
  return filteredTestcases.value.filter(item => {
    const keyword = testcaseSelectorFilters.keyword.trim().toLowerCase()
    const matchKeyword = !keyword || item.title?.toLowerCase().includes(keyword)
    const matchPriority = !testcaseSelectorFilters.priority || item.priority === testcaseSelectorFilters.priority
    const matchType = !testcaseSelectorFilters.test_type || item.test_type === testcaseSelectorFilters.test_type
    return matchKeyword && matchPriority && matchType
  })
})

const getCurrentPlanForm = () => (
  testcaseSelectorMode.value === 'edit' ? editPlanForm : newPlanForm
)

const syncDialogTableSelection = async () => {
  await nextTick()
  if (!testcaseSelectorTableRef.value) return
  isSyncingTestcaseSelectorSelection.value = true
  try {
    testcaseSelectorTableRef.value.clearSelection()
    testcaseSelectorList.value.forEach(item => {
      if (testcaseTempSelectedIds.value.includes(item.id)) {
        testcaseSelectorTableRef.value.toggleRowSelection(item, true)
      }
    })
    await nextTick()
  } finally {
    isSyncingTestcaseSelectorSelection.value = false
  }
}

const openTestcaseSelector = async (mode) => {
  testcaseSelectorMode.value = mode
  const currentForm = getCurrentPlanForm()
  if (!currentForm.projects || currentForm.projects.length === 0) {
    ElMessage.warning(t('execution.selectProjectBeforeOpenTestcases'))
    return
  }

  if (!filteredTestcases.value.length) {
    await loadTestcasesByProjects(currentForm.projects)
  }

  testcaseTempSelectedIds.value = [...currentForm.testcases]
  testcaseSelectorVisible.value = true
  await syncDialogTableSelection()
}

const handleTestcaseSelectorSelectionChange = (selection) => {
  if (isSyncingTestcaseSelectorSelection.value) {
    return
  }
  const visibleIds = testcaseSelectorList.value.map(item => item.id)
  const hiddenSelectedIds = testcaseTempSelectedIds.value.filter(id => !visibleIds.includes(id))
  testcaseTempSelectedIds.value = [
    ...hiddenSelectedIds,
    ...selection.map(item => item.id)
  ]
}

const confirmTestcaseSelection = () => {
  const currentForm = getCurrentPlanForm()
  currentForm.testcases = [...testcaseTempSelectedIds.value]
  testcaseSelectorVisible.value = false
}

const resetTestcaseSelectorFilters = async () => {
  testcaseSelectorFilters.keyword = ''
  testcaseSelectorFilters.priority = ''
  testcaseSelectorFilters.test_type = ''
  await syncDialogTableSelection()
}

const getTestcasePriorityText = (priority) => {
  const textMap = {
    low: t('testcase.low'),
    medium: t('testcase.medium'),
    high: t('testcase.high'),
    critical: t('testcase.critical')
  }
  return textMap[priority] || priority
}

const getTestcaseTypeText = (type) => {
  const textMap = {
    functional: t('testcase.functional'),
    integration: t('testcase.integration'),
    api: t('testcase.api'),
    ui: t('testcase.ui'),
    performance: t('testcase.performance'),
    security: t('testcase.security')
  }
  return textMap[type] || type
}

const createPlan = async () => {
  try {
    await planFormRef.value.validate()
    creating.value = true

    await api.post('/executions/plans/', newPlanForm)
    ElMessage.success(t('execution.createSuccess'))
    isCreatePlanDialogOpen.value = false
    resetPlanForm()
    fetchTestPlans()
  } catch (error) {
    if (error.name !== 'ValidateError') {
      setPlanFieldErrors(newPlanFieldErrors, error)
      ElMessage.error(error.response?.data?.detail || t('execution.createFailed'))
    }
  } finally {
    creating.value = false
  }
}

const viewPlan = (id) => {
  router.push(`/ai-generation/executions/${id}`)
}

const editPlan = async (plan) => {
  editPlanSaveGeneration += 1
  const requestedId = String(plan?.id)
  const request = editPlanRequestGate.begin(requestedId, captureEditPlanContext())
  const isCurrentRequest = () => editPlanRequestGate.isCurrent(
    request, plan?.id, captureEditPlanContext(),
  )

  try {
    const response = await api.get(`/executions/plans/${requestedId}/`)
    if (!isCurrentRequest()) return false

    const planDetail = response.data
    if (!canWritePlan(planDetail)) {
      ElMessage.warning(t('execution.planWriteRequired'))
      return false
    }

    const projectIds = planDetail.project_ids || planDetail.projects?.map(projectName => {
      const project = projects.value.find(item => item.name === projectName)
      return project ? project.id : projectName
    }) || []
    await Promise.all([
      loadTestcasesByProjects(projectIds),
      loadEligibleAssignees(projectIds)
    ])
    if (!isCurrentRequest()) return false

    const eligibleAssigneeIds = new Set(users.value.map(user => String(user.id)))
    Object.assign(editPlanForm, {
      id: planDetail.id,
      name: planDetail.name,
      description: planDetail.description || '',
      projects: projectIds,
      version: planDetail.version_id ?? (planDetail.version ? versions.value.find(version => version.name === planDetail.version)?.id : null),
      testcases: planDetail.testcases?.map(testcase => testcase.id) || [],
      assignees: (planDetail.assignees || []).filter(id => eligibleAssigneeIds.has(String(id))),
      is_active: planDetail.is_active
    })
    editPlanForm.version = retainCoveredVersion(editPlanForm.version, versions.value, editPlanForm.projects)
    editPlanFieldErrors.value = {}
    editPlanFormRef.value?.clearValidate()
    isEditPlanDialogOpen.value = true
    return true
  } catch (error) {
    if (!isCurrentRequest()) return false
    ElMessage.error(t('execution.fetchDetailFailed'))
    return false
  }
}

const updatePlan = async () => {
  const saveGeneration = ++editPlanSaveGeneration
  const planId = String(editPlanForm.id)
  const ownsSave = () => saveGeneration === editPlanSaveGeneration
    && isEditPlanDialogOpen.value
    && String(editPlanForm.id) === planId
  try {
    await editPlanFormRef.value.validate()
    if (!ownsSave()) return false
    updating.value = true

    const updateData = {
      name: editPlanForm.name,
      description: editPlanForm.description,
      projects: editPlanForm.projects,
      version: editPlanForm.version,
      testcases: editPlanForm.testcases,
      assignees: editPlanForm.assignees,
      is_active: editPlanForm.is_active
    }

    await api.put(`/executions/plans/${planId}/`, updateData)
    if (!ownsSave()) return false
    ElMessage.success(t('execution.updateSuccess'))
    await fetchTestPlans()
    if (!ownsSave()) return false
    isEditPlanDialogOpen.value = false
    updating.value = false
    resetEditForm()
    return true
  } catch (error) {
    if (!ownsSave()) return false
    if (error.name !== 'ValidateError') {
      setPlanFieldErrors(editPlanFieldErrors, error)
      ElMessage.error(error.response?.data?.detail || t('execution.updateFailed'))
    }
  } finally {
    if (ownsSave()) updating.value = false
  }
}

const resetEditForm = () => {
  editPlanSaveGeneration += 1
  editPlanRequestGate.invalidate()
  clearEligibleAssignees()
  testcaseRequestSequence += 1
  filteredTestcases.value = []
  loadingTestcases.value = false
  Object.assign(editPlanForm, {
    id: null,
    name: '',
    description: '',
    projects: [],
    version: null,
    testcases: [],
    assignees: [],
    is_active: true
  })
  editPlanFieldErrors.value = {}
  editPlanFormRef.value?.resetFields()
}

const togglePlanStatus = async (plan) => {
  if (!canWritePlan(plan)) return false
  try {
    const action = plan.is_active ? t('execution.closePlan') : t('execution.activatePlan')
    await ElMessageBox.confirm(t('execution.toggleStatusConfirm', { action }), t('common.confirm'), {
      type: 'warning'
    })

    await api.patch(`/executions/plans/${plan.id}/`, {
      is_active: !plan.is_active
    })

    ElMessage.success(t('execution.toggleStatusSuccess', { action }))
    fetchTestPlans()
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error(t('execution.toggleStatusFailed'))
    }
  }
}

const openCreatePlanDialog = () => {
  if (!writableProjects.value.length) return false
  resetPlanForm()
  isCreatePlanDialogOpen.value = true
}

const resetPlanForm = () => {
  createPlanFlow += 1
  testcaseRequestSequence += 1
  clearEligibleAssignees()
  Object.assign(newPlanForm, {
    name: '',
    description: '',
    projects: [], // 改为数组
    version: null,
    testcases: [],
    assignees: []
  })
  filteredTestcases.value = [] // 清空过滤后的测试用例
  loadingTestcases.value = false // 重置加载状态
  newPlanFieldErrors.value = {}
  suitePrefillName.value = ''
  planFormRef.value?.resetFields()
}

const prefillPlanFromSuite = async () => {
  const rawSuiteId = router.currentRoute.value.query.suite_id
  const suiteId = Number(Array.isArray(rawSuiteId) ? rawSuiteId[0] : rawSuiteId)
  if (!Number.isSafeInteger(suiteId) || suiteId <= 0 || disposed || isCreatePlanDialogOpen.value) return false

  resetPlanForm()
  const request = createPlanFlow
  const isCurrent = () => {
    const currentSuiteId = router.currentRoute.value.query.suite_id
    return !disposed && request === createPlanFlow && !isCreatePlanDialogOpen.value &&
      Number(Array.isArray(currentSuiteId) ? currentSuiteId[0] : currentSuiteId) === suiteId
  }
  try {
    const response = await api.get(`/testsuites/${suiteId}/`)
    if (!isCurrent()) return false
    const suite = response.data || {}
    const projectId = Number(suite.project?.id ?? suite.project_id)
    const project = projects.value.find(item => Number(item.id) === projectId)
    if (!project || project.can_write !== true) {
      ElMessage.warning(message('execution.planFromSuiteNoWrite', null, 'You need write access to the suite project to create a plan.'))
      return false
    }

    suitePrefillName.value = suite.name || ''
    newPlanForm.name = `${suite.name || ''} - ${message('execution.planSuffix', null, 'execution plan')}`.trim()
    newPlanForm.description = suite.description || ''
    newPlanForm.projects = [projectId]
    await Promise.all([
      loadTestcasesByProjects([projectId]),
      loadEligibleAssignees([projectId])
    ])
    if (!isCurrent()) return false
    const availableCaseIds = filteredTestcases.value.map(testCase => testCase.id)
    newPlanForm.testcases = selectSuiteCaseIds(suite, availableCaseIds)
    isCreatePlanDialogOpen.value = true
    return true
  } catch (error) {
    if (isCurrent()) ElMessage.error(error.response?.data?.detail || message('execution.planFromSuiteFailed', null, 'Unable to load this suite for a plan.'))
    return false
  }
}

const applyFilters = () => {
  currentPage.value = 1
  fetchTestPlans()
}

const resetFilters = () => {
  Object.assign(filters, {
    project: null,
    is_active: null
  })
  currentPage.value = 1
  fetchTestPlans()
}

const handleSizeChange = (val) => {
  pageSize.value = val
  currentPage.value = 1
  fetchTestPlans()
}

const handleCurrentChange = (val) => {
  currentPage.value = val
  fetchTestPlans()
}

const formatDate = (dateString) => {
  if (!dateString) return '-'
  return new Date(dateString).toLocaleString()
}

// 处理选择变化
const handleSelectionChange = (selection) => {
  selectedPlans.value = selection
}

// 获取序号
const getSerialNumber = (index) => {
  return (currentPage.value - 1) * pageSize.value + index + 1
}

// 批量删除
const batchDeletePlans = async () => {
  if (selectedPlans.value.some(plan => !canWritePlan(plan))) {
    ElMessage.warning(t('execution.planWriteRequired'))
    return false
  }
  if (selectedPlans.value.length === 0) {
    ElMessage.warning(t('execution.selectFirst'))
    return
  }

  try {
    await ElMessageBox.confirm(
      t('execution.batchDeleteConfirm', { count: selectedPlans.value.length }),
      t('common.warning'),
      {
        confirmButtonText: t('common.confirm'),
        cancelButtonText: t('common.cancel'),
        type: 'warning'
      }
    )

    isDeleting.value = true
    let successCount = 0
    let failCount = 0

    for (const plan of selectedPlans.value) {
      try {
        await api.delete(`/executions/plans/${plan.id}/`)
        successCount++
      } catch (error) {
        console.error(`删除测试计划 ${plan.id} 失败:`, error)
        failCount++
      }
    }

    if (successCount > 0) {
      if (failCount > 0) {
        ElMessage.success(t('execution.batchDeletePartialSuccess', { successCount, failCount }))
      } else {
        ElMessage.success(t('execution.batchDeleteSuccess', { successCount }))
      }
    } else {
      ElMessage.error(t('execution.batchDeleteFailed'))
    }

    selectedPlans.value = []
    fetchTestPlans()

  } catch (error) {
    if (error !== 'cancel') {
      console.error('批量删除失败:', error)
      ElMessage.error(t('execution.batchDeleteFailed'))
    }
  } finally {
    isDeleting.value = false
  }
}

watch(isEditPlanDialogOpen, (open) => {
  if (!open) {
    editPlanSaveGeneration += 1
    clearEligibleAssignees()
  }
})

watch(testcaseSelectorList, () => {
  if (testcaseSelectorVisible.value) {
    syncDialogTableSelection()
  }
})

onBeforeUnmount(() => {
  disposed = true
  createPlanFlow += 1
  testcaseRequestSequence += 1
  clearEligibleAssignees()
  editPlanRequestGate.invalidate()
  loadingTestcases.value = false
})

onMounted(async () => {
  fetchTestPlans()
  await fetchBasicData()
  await prefillPlanFromSuite()
})
</script>

<style scoped>
.execution-list {
  padding: 20px;
}

.suite-prefill-notice {
  margin-bottom: 16px;
}

.header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}

.header-actions {
  display: flex;
  gap: 10px;
}

.filter-bar {
  margin-bottom: 20px;
  padding: 16px;
  background: #f8f9fa;
  border-radius: 4px;
}

.pagination {
  margin-top: 20px;
  display: flex;
  justify-content: center;
}

.testcase-picker-trigger {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.testcase-selection-tip {
  color: #606266;
  font-size: 14px;
}

.testcase-selector-container {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.testcase-search-bar {
  padding: 16px;
  background: #f8f9fa;
  border-radius: 6px;
}

.priority-tag.low {
  color: #67c23a;
}

.priority-tag.medium {
  color: #e6a23c;
}

.priority-tag.high,
.priority-tag.critical {
  color: #f56c6c;
}

.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

/* 操作列：固定右列，按钮强制单行不换行（列宽已留足空间） */
:deep(.action-col .cell) {
  white-space: nowrap;
}
</style>
